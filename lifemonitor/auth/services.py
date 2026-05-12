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

import base64
import logging
import secrets
from functools import wraps

import flask_login
from connexion.exceptions import OAuthProblem, OAuthScopeProblem
from flask import current_app, g, request, url_for
from werkzeug.local import LocalProxy

from lifemonitor.auth.models import Anonymous, ApiKey, User
from lifemonitor.db import app_context_if_missing
from lifemonitor.exceptions import LifeMonitorException
from lifemonitor.lang import messages

# Config a module level logger
logger = logging.getLogger(__name__)

# setup login manager
login_manager = flask_login.LoginManager()
login_manager.anonymous_user = Anonymous


class NotAuthorizedException(LifeMonitorException):
    def __init__(self, detail=None,
                 type="about:blank", status=401, instance=None, **kwargs):
        super().__init__(title="Unauthorized",
                         detail=detail, status=status, **kwargs)


@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


@login_manager.request_loader
def load_user_from_header(_req):
    try:
        header_val = request.headers.get('Authorization', None)
        if "Basic" in header_val:
            header_val = header_val.replace('Basic ', '', 1)
            header_val = base64.b64decode(header_val).decode()
            username, password = header_val.split(':')
            user = User.query.filter_by(username=username).first()
            if user and user.verify_password(password):
                return user
    except TypeError:
        pass
    return None


@flask_login.user_loaded_from_request.connect
def user_loaded_from_request(app, user=None):
    logger.debug("User loaded from request: %s", user)
    g.login_via_request = True


def login_user(user, remember=False, duration=None, force=False, fresh=True):
    logger.debug("User logged in: %s", user)
    logger.debug("g.get('login_via_request'): %r", g.get('login_via_request'))

    # signal if API key is provided or Token is in the request header
    if request.headers.get('ApiKey', None) or request.headers.get('Authorization', None):
        flask_login.user_loaded_from_request.send(current_app._get_current_object(), user=user)
        logger.debug("g.get('login_via_request'): %r", g.get('login_via_request'))
    else:
        logger.debug("Not logged in via request")

    flask_login.login_user(user, remember=remember, duration=duration, force=force, fresh=fresh)


def logout_user():
    flask_login.logout_user()


def login_registry(registry):
    g.workflow_registry = registry


def logout_registry():
    g.workflow_registry = None


def _current_registry():
    return g.workflow_registry if "workflow_registry" in g else None


current_registry = LocalProxy(lambda: _current_registry())

current_user = flask_login.current_user


def is_user_or_registry_authenticated():
    logger.debug(f"The current user: {current_user}")
    logger.debug(f"The current registry: {current_registry}")
    logger.debug(f"Request args: {request.args}")
    # raise unauthorized if no user nor registry in session
    if not current_registry and current_user.is_anonymous:
        raise NotAuthorizedException(detail=messages.unauthorized_no_user_nor_registry)
    # if there is a registry user in session
    # check whether his token issued by the registry is valid
    if current_registry and not current_user.is_anonymous:
        if current_registry.name not in current_user.oauth_identity:
            raise NotAuthorizedException(
                detail=messages.unauthorized_user_without_registry_identity.format(current_registry.name),
                authorization_url=url_for('oauth2provider.authorize',
                                          name=current_registry.name, next=request.url))


def authorized(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        is_user_or_registry_authenticated()
        return func(*args, **kwargs)
    return wrapper


def authorized_by_session_or_apikey(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        apiKey = request.headers.get('ApiKey', None)
        if not apiKey:
            authHeader = request.headers.get('Authorization', None)
            if authHeader:
                apiKey = authHeader.replace('ApiKey ', '')
        if not apiKey:
            raise NotAuthorizedException()
        check_api_key(api_key=apiKey, required_scopes=())
        is_user_or_registry_authenticated()
        return func(*args, **kwargs)
    return wrapper


def generate_new_api_key(user, scope, length=40) -> ApiKey:
    api_key = ApiKey(key=secrets.token_urlsafe(length), user=user, scope=scope)
    api_key.save()
    return api_key


def delete_api_key(user, api_key) -> ApiKey:
    api_key = ApiKey.find(api_key)
    if api_key and api_key.user == user:
        api_key.delete()


def check_api_key(api_key, required_scopes=None):
    # NB: connexion 3 runs this in ASGI middleware, outside the Flask request context.
    # We only validate the credential and return the token_info dict; the Flask-side
    # effect (login_user) happens in the ``apply_connexion_security_context`` before_request
    # hook (see lifemonitor/app.py).
    logger.debug("Checking the ApiKey; scopes required: %r", required_scopes)
    with app_context_if_missing():
        ak = ApiKey.find(api_key)
        if not ak:
            raise OAuthProblem(detail="Invalid ApiKey")
        if required_scopes and not ak.check_scopes(required_scopes):
            raise OAuthScopeProblem(token_scopes=set((ak.scope or "").split()),
                                    required_scopes=set(required_scopes))
        return {"uid": ak.user.id, "sub": ak.user.id, "scope": ak.scope or ""}


def check_cookie(cookie, required_scopes=None):
    # ``cookieAuth`` security scheme: ``cookie`` is the value of the signed Flask session cookie.
    # (connexion 3 tries the security schemes declared on the operation in order, so an ApiKey/
    # Bearer header is handled by its own scheme -- no need to delegate here.)
    logger.debug("Checking the session cookie; scopes required: %r", required_scopes)
    if not cookie:
        return None
    with app_context_if_missing():
        try:
            serializer = current_app.session_interface.get_signing_serializer(current_app)
            data = serializer.loads(cookie) if serializer is not None else None
        except Exception as e:
            logger.debug("Unable to decode the session cookie: %r", e)
            return None
    if not data:
        return None
    user_id = data.get("_user_id")
    if user_id is None:
        return None
    return {"uid": int(user_id), "sub": int(user_id)}
