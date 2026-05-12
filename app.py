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

from lifemonitor.app import create_app

# initialise logger
logger = logging.getLogger(__name__)

# ``application`` is the Flask app (used e.g. by ``cli/admin.py`` via ``application.cli``).
application = create_app(init_app=True)
# ``asgi_application`` is the Connexion (ASGI) wrapper -- this is what serves the API.
# In production: ``gunicorn -k uvicorn_worker.UvicornWorker app:asgi_application``.
asgi_application = application.connexion_app


def start_app_server():
    """Start the development server (uvicorn, via Connexion)."""
    reload = os.environ.get("LIFEMONITOR_ENV", 'production') == 'development'
    asgi_application.run(
        # uvicorn needs the app as an import string to enable the auto-reloader
        "app:asgi_application" if reload else None,
        host="0.0.0.0", port=8000,
        ssl_certfile=os.environ.get("LIFEMONITOR_TLS_CERT", './certs/lm.crt'),
        ssl_keyfile=os.environ.get("LIFEMONITOR_TLS_KEY", './certs/lm.key'),
        reload=reload,
    )


if __name__ == '__main__':
    start_app_server()
