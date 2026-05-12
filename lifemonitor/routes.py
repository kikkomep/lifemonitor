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


def register_routes(connexion_app, specs_dir="./specs"):
    """
    Register routes of the application.

    :param connexion_app: a ``connexion.FlaskApp`` instance (``connexion_app.app`` is the Flask app)
    :param specs_dir: path to the specs folder
    :return:
    """
    import lifemonitor.api as api
    import lifemonitor.auth as auth

    # the API endpoints are described by OpenAPI specs and registered on the Connexion app
    api.register_api(connexion_app, specs_dir)
    # the auth endpoints are plain Flask blueprints registered on the underlying Flask app
    auth.register_api(connexion_app.app, specs_dir)
