"""The production Nextcloud settings, as far as the test stack can use them.

Taken from deploy/nextcloud/nextcloud-config.json and deploy/nextcloud/externalstorage.json,
so that the tests follow the production settings when those change. What does not
apply is left out: the LDAP and branding settings, the web root of the production
proxy and the production host names.
"""

import json

from .variants import NEXTCLOUD_DIR

DROP_SYSTEM = {
    "trusted_domains",
    "htaccess.RewriteBase",
    "overwritewebroot",
    "ldapIgnoreNamingRules",
}
DROP_APPS = {"user_ldap", "theming"}


def system_and_apps_config():
    config = json.loads((NEXTCLOUD_DIR / "nextcloud-config.json").read_text())
    return {
        "system": {k: v for k, v in config["system"].items() if k not in DROP_SYSTEM},
        "apps": {k: v for k, v in config["apps"].items() if k not in DROP_APPS},
    }


def production_storage():
    """The production external storage, a list with one entry."""
    return json.loads((NEXTCLOUD_DIR / "externalstorage.json").read_text())
