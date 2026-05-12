# Copyright (c) 2020-2026 CRS4
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.

import logging
import os
import time

import connexion
from flask import Flask, g, jsonify, redirect, render_template, request, url_for
from flask_cors import CORS
from flask_migrate import Migrate
from werkzeug.routing.exceptions import RequestRedirect

import lifemonitor.config as config
from lifemonitor import errors as errors_controller
from lifemonitor import redis
from lifemonitor.auth.services import current_user
from lifemonitor.integrations import init_integrations
from lifemonitor.metrics import init_metrics
from lifemonitor.routes import register_routes
from lifemonitor.tasks import init_task_queues
from lifemonitor.utils import get_domain

from . import commands
from .cache import init_cache
from .db import db, set_current_app
from .exceptions import handle_exception
from .mail import init_mail
from .serializers import ma

# set module level logger
logger = logging.getLogger(__name__)


def create_app(
    env=None,
    settings=None,
    init_app=True,
    init_integrations=True,
    maintenance_mode=False,
    worker=False,
    load_jobs=True,
    **kwargs,
):
    """
    App factory method to create and configure the Flask application instance.
    :param env: The environment to run the app in (e.g., 'production', 'development').
    :param settings: Additional settings to configure the app.
    :param init_app: Flag to initialize the app.
    :param init_integrations: Flag to initialize integrations.
    :param worker: Flag to indicate if the app is running as a worker.
    :param load_jobs: Flag to load background jobs.
    :param kwargs: Additional keyword arguments for Flask app.
    :return: Configured Flask app instance.
    """
    # set app env
    app_env = env or os.environ.get("LIFEMONITOR_ENV", "production")
    if app_env != "production":
        # Set the DEBUG_METRICS env var to also enable the
        # prometheus metrics exporter when running in development mode
        os.environ["DEBUG_METRICS"] = "true"
    # load app config
    app_config = config.get_config_by_name(app_env, settings=settings)
    # set the FlaskApp instance path
    flask_app_instance_path = getattr(app_config, "FLASK_APP_INSTANCE_PATH", None)
    # create the Connexion (ASGI) application; it builds and wraps the underlying Flask app
    # (connexion 3.x is ASGI-first: the previous ``connexion.Api(...).blueprint`` pattern is gone).
    flask_kwargs = {"instance_relative_config": True}
    if flask_app_instance_path:
        flask_kwargs["instance_path"] = flask_app_instance_path
    flask_kwargs.update(kwargs)
    connexion_app = connexion.FlaskApp(__name__, server_args=flask_kwargs)
    # the underlying Flask app, configured/used as before
    app = connexion_app.app
    # keep a back-reference so initialize_app()/register_routes() can register OpenAPI specs
    app.connexion_app = connexion_app
    # remember this Flask app so context-less code paths (e.g. connexion 3's ASGI security
    # middleware running the x-*InfoFunc handlers) can push an app context when needed
    set_current_app(app)
    # register handler for app specific exception
    app.register_error_handler(Exception, handle_exception)
    # connexion 3 sets ``TRAP_HTTP_EXCEPTIONS=True`` and re-raises every werkzeug HTTPException as
    # a starlette HTTPException (handled by its middleware as ``problem+json``). That breaks the
    # implicit trailing-slash redirect (``RequestRedirect``), which would otherwise lose its
    # ``Location`` header. Register a more-specific handler so those keep working as real redirects.
    app.register_error_handler(RequestRedirect, lambda e: e.get_response())
    # set config object
    app.config.from_object(app_config)
    # load the file specified by the FLASK_APP_CONFIG_FILE environment variable
    # variables defined here will override those in the default configuration
    if os.environ.get("FLASK_APP_CONFIG_FILE", None):
        app.config.from_envvar("FLASK_APP_CONFIG_FILE")
    # set worker flag
    app.config["WORKER"] = worker
    # append proxy settings
    app.config["PROXY_ENTRIES"] = config.load_proxy_entries(app.config)

    # initialize the application
    if init_app:
        with app.app_context() as ctx:
            initialize_app(
                app, ctx, load_jobs=load_jobs, load_integrations=init_integrations,
                maintenance_mode=maintenance_mode
            )

    @app.route("/")
    def index():
        if not current_user.is_authenticated:
            return render_template("index.j2")
        return redirect(url_for("auth.index"))

    @app.route("/profile")
    def profile():
        return redirect(url_for("auth.index", back=request.args.get("back", False)))

    # append routes to check app health
    @app.route("/health")
    def health():
        return jsonify("healthy")

    @app.route("/openapi.html")
    def openapi():
        return redirect("/static/specs/apidocs.html", code=302)

    @app.route("/maintenance")
    def maintenance():
        if not app.config.get("MAINTENANCE_MODE", False):
            return redirect(url_for("index"))
        return render_template("maintenance/maintenance.j2",
                               main_message=app.config.get("MAINTENANCE_MODE_MAIN_MESSAGE", None),
                               secondary_message=app.config.get("MAINTENANCE_MODE_SECONDARY_MESSAGE", None))

    @app.before_request
    def set_request_start_time():
        request.start_time = time.time()
        if app.config.get("MAINTENANCE_MODE", False):
            logger.debug("Application is running in maintenance mode. Request %s cannot be served!", request.path)
            if not request.path.startswith("/maintenance"):
                return redirect('/maintenance')

    @app.before_request
    def apply_connexion_security_context():
        # connexion 3 runs the OpenAPI security functions (x-*InfoFunc) in ASGI middleware,
        # outside the Flask request context: they only validate the credential and return a
        # ``token_info`` dict (stored in connexion.context). Here -- inside the Flask request --
        # we apply the Flask-side effects: log the user in, set the current registry / OAuth2 client.
        try:
            from connexion.context import context as _connexion_context
            token_info = _connexion_context.get("token_info") if _connexion_context else None
        except (RuntimeError, AttributeError):
            token_info = None
        if not token_info:
            return
        uid = token_info.get("uid") or token_info.get("sub")
        if uid is not None:
            from lifemonitor.auth.models import User
            from lifemonitor.auth.services import login_user as _login_user
            user = User.query.get(int(uid))
            if user is not None:
                _login_user(user)
        oauth2_client_id = token_info.get("oauth2_client_id")
        if oauth2_client_id:
            from lifemonitor.auth.oauth2.server.models import Client
            g.oauth2client = Client.query.filter_by(client_id=oauth2_client_id).first()
        registry_id = token_info.get("registry_id")
        if registry_id:
            from lifemonitor.api.models import WorkflowRegistry
            from lifemonitor.auth.services import login_registry as _login_registry
            registry = WorkflowRegistry.query.get(registry_id)
            if registry is not None:
                _login_registry(registry)

    @app.after_request
    def log_response(response):
        logger = logging.getLogger("response")
        # logger.debug("Current user: %s", current_user)
        # logger.debug("request: %s %s %s %s %s %s",
        #              request.remote_addr, request.method, request.path,
        #              request.scheme, request.full_path, request.referrer,
        #              )
        # for h in request.headers:
        #     logger.debug("header: %s %s", h, request.headers.get(h, None))
        # log the request
        processing_time = time.time() * 1000.0 - request.start_time * 1000.0
        logger.info(
            "resp: %s %s %s %s %s %s %s %s %0.3fms",
            request.remote_addr,
            request.method,
            request.path,
            request.scheme,
            response.status,
            response.content_length,
            request.referrer,
            request.user_agent,
            processing_time,
        )
        # return the response
        return response

    # NB: return the Flask app (as before). The Connexion (ASGI) wrapper -- needed only by the
    # API server / OpenAPI routes -- is reachable as ``app.connexion_app``.
    return app


def initialize_app(
    app: Flask,
    app_context,
    prom_registry=None,
    load_jobs: bool = True,
    load_integrations: bool = True,
    maintenance_mode: bool = False
):
    # init tmp folder
    os.makedirs(app.config.get("BASE_TEMP_FOLDER"), exist_ok=True)
    # enable CORS
    CORS(app, expose_headers=["Content-Type", "X-CSRFToken"], supports_credentials=True)
    # configure logging
    config.configure_logging(app)
    # check if the app is running in maintenance mode
    if app.config.get("MAINTENANCE_MODE", maintenance_mode) or maintenance_mode:
        logger.warning("Application is running in maintenance mode")
        # init Redis connection
        redis.init(app)
        # configure app DB
        db.init_app(app)
        # initialize Migration engine
        Migrate(app, db)
        # initialize cache
        init_cache(app)
        # register commands
        commands.register_commands(app)
    else:
        # log initialization start
        logger.info("Initializing the application...")
        # register error handlers
        errors_controller.register_api(app)
        # init Redis connection
        redis.init(app)
        # configure app DB
        db.init_app(app)
        # initialize Migration engine
        Migrate(app, db)
        # initialize cache
        init_cache(app)
        # configure serializer engine (Flask Marshmallow)
        ma.init_app(app)
        # configure app routes (needs the Connexion app to register the OpenAPI specs)
        register_routes(app.connexion_app)
        # init scheduler/worker for async tasks
        init_task_queues(app, load_jobs=load_jobs)
        # init mail system
        init_mail(app)
        # initialize integrations
        if load_integrations:
            init_integrations(app)
        # initialize metrics engine
        init_metrics(app, prom_registry)
        # register commands
        commands.register_commands(app)
        # register the domain filter with Jinja
        app.jinja_env.filters["domain"] = get_domain
        # initialize the profiler
        if app.config.get("ENABLE_PROFILER", False):
            from werkzeug.middleware.profiler import ProfilerMiddleware
            profiler_default_dir = f"{app.config.get('BASE_TEMP_FOLDER', '/tmp')}/profiler"
            profiler_dir = app.config.get("PROFILER_PATH", profiler_default_dir)
            os.makedirs(profiler_dir, exist_ok=True)
            app.config["PROFILE"] = True
            if app.wsgi_app is None or not isinstance(app.wsgi_app, ProfilerMiddleware):
                app.wsgi_app = ProfilerMiddleware(
                    app.wsgi_app,
                    restrictions=[30],
                    profile_dir=profiler_dir,
                    filename_format="{method}-{path}-{time:.0f}-{elapsed:.0f}ms.prof",
                )
        # log initialization end
        logger.info("LifeMonitor App initialized!")
