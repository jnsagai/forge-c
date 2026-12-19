"""Select SWE.3 engineering rules from the sealed peripheral identity."""

from functools import lru_cache

from ..common import CONFIG_DIR, load_yaml
from .swe2_acceptance import identity


MODULE_RULES = CONFIG_DIR / "swe3-module-rules.yaml"


@lru_cache(maxsize=16)
def rules_for(module):
    profile = load_yaml(MODULE_RULES)
    if not isinstance(profile, dict) or profile.get("version") != 1 or not isinstance(profile.get("modules"), dict):
        raise ValueError("SWE3_MODULE_RULES_INVALID")
    selected = profile["modules"].get(module, {})
    if not isinstance(selected, dict):
        raise ValueError(f"SWE3_MODULE_RULES_INVALID:{module}")
    return selected


def module(bundle):
    return bundle.get("module") or bundle.get("manifest", {}).get("peripheral")


def rules(bundle):
    return rules_for(module(bundle))


def binding(bundle):
    return identity({"module": module(bundle), "rules": rules(bundle)})
