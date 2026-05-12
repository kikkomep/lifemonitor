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

from connexion.exceptions import OAuthProblem

from lifemonitor.auth.oauth2.server.models import AuthorizationServer, Token
from lifemonitor.db import app_context_if_missing

# Set the module level logger
logger = logging.getLogger(__name__)

# Instantiate the OAuth server
server = AuthorizationServer()


def get_token_scopes(access_token, required_scopes=None):
    """OpenAPI ``x-tokenInfoFunc``: validate the OAuth2 access token and return its info.

    NB: connexion 3 calls this from ASGI middleware, outside the Flask request context, so it
    only validates the token and returns the ``token_info`` dict (``scope`` + user/client ids).
    The Flask-side effects (``login_user`` / ``login_registry`` / ``g.oauth2client``) are applied
    by the ``apply_connexion_security_context`` before_request hook (see lifemonitor/app.py).
    """
    with app_context_if_missing():
        token = Token.find(access_token)
        if not token:
            logger.debug("Access token not found")
            raise OAuthProblem(detail="Invalid token")
        logger.debug("Found a token: %r", token)
        if token.is_expired():
            raise OAuthProblem(detail="Token expired")
        if token.is_revoked():
            raise OAuthProblem(detail="Token revoked")
        result = {
            "scope": token.scope or "",
            "uid": token.user.id if token.user else None,
            "sub": token.user.id if token.user else None,
        }
        if token.client is not None:
            result["oauth2_client_id"] = token.client.client_id
            from lifemonitor.api.models import WorkflowRegistry
            registry = WorkflowRegistry.find_by_client_id(token.client.client_id)
            if registry is not None:
                result["registry_id"] = registry.id
        return result
