"""Format address parts with the OpenCage address-formatting templates (data/worldwide.yaml)."""
import os, re
import chevron, yaml

_W = yaml.safe_load(open(os.path.join(os.path.dirname(__file__), "..", "data", "worldwide.yaml"), encoding="utf-8"))


def _first(text, render):
    for alt in text.split("||"):
        r = render(alt).strip()
        if r:
            return r
    return ""


def format_address(code, parts):
    cfg = _W.get(code) or {}
    while "use_country" in cfg:
        cfg = _W.get(cfg["use_country"]) or {}
    tpl = cfg.get("address_template") or _W["default"]["address_template"]
    data = {k: v for k, v in parts.items() if v}
    out = chevron.render(tpl, {**data, "first": _first})
    for pat, rep in cfg.get("postformat_replace", []):
        out = re.sub(pat, re.sub(r"\$(\d)", r"\\\1", rep), out)
    lines = [re.sub(r"\s+", " ", l).strip(" ,") for l in out.split("\n")]
    return [l for l in lines if l]
