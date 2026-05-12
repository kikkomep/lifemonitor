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
import pathlib
import re

from lifemonitor.api import models

from .serializers import ma

logger = logging.getLogger(__name__)


def register_testing_services_credentials(conf):
    token_mgt = models.TestingServiceTokenManager.get_instance()

    # Compile regex pattern once to match keys ending with _TESTING_SERVICE_TOKEN or _TESTING_SERVICE_URL
    pattern = re.compile(r'(.+)_TESTING_SERVICE_(TOKEN|URL)')

    service_credentials = {}

    if conf is None:
        conf = {}

    # Collect matching environment and conf variables into a nested dictionary keyed by service name
    for source in (os.environ, conf):
        for k, v in source.items():
            if v:
                match = pattern.match(k)
                if match:
                    service_name, key_type = match.group(1), match.group(2)
                    if service_name not in service_credentials:
                        service_credentials[service_name] = {}
                    service_credentials[service_name][key_type] = v
                    service_credentials[service_name]['TYPE'] = \
                        conf.get(f"{service_name}_TESTING_SERVICE_TYPE", service_name.lower().split('_')[0])

    # Initialize tokens for each service using the collected credentials
    for service_name, creds in service_credentials.items():
        try:
            url = creds.get('URL')
            token = creds.get('TOKEN')
            service_type = creds.get('TYPE')

            if not url or not token or not service_type:
                raise KeyError("Missing one of URL, TOKEN or TYPE")

            service_class = models.TestingService.get_service_class(service_type)
            token_mgt.add_token(url, models.TestingServiceToken(service_class.token_type, token))
            logger.info(f"System token configured for the service '{url}' (type: {service_type})")
        except (KeyError, IndexError) as e:
            logger.error(f"Error during token initialization of testing service '{url if 'url' in locals() else '?'}': {str(e)}")


def register_api(connexion_app, specs_dir):
    # connexion 3.x: register the OpenAPI spec on the Connexion (ASGI) app
    # instead of the old ``connexion.Api(...).blueprint`` mounted on Flask.
    # NB: pass an *absolute* path -- connexion 3 resolves a relative spec path
    # against the app's ``specification_dir`` (the import package dir), not cwd.
    spec_path = pathlib.Path(specs_dir, 'api.yaml').resolve()
    connexion_app.add_api(spec_path,
                          validate_responses=True,
                          arguments={'global': 'global_value'})
    ma.init_app(connexion_app.app)
    register_testing_services_credentials(connexion_app.app.config)
