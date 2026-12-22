"""
Prints the API's OpenAPI (Swagger) document to stdout. No database is needed.

    python -m scripts.export_openapi json   # OpenAPI 3 JSON
    python -m scripts.export_openapi yaml   # OpenAPI 3 YAML
    python -m scripts.export_openapi html   # standalone Swagger UI page, spec embedded

`make openapi` writes all three to docs/.
"""

import json
import sys

import yaml

from app.main import app

SWAGGER_UI_VERSION = "5.17.14"

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{title} {version} — Swagger UI</title>
  <link rel="stylesheet"
        href="https://unpkg.com/swagger-ui-dist@{ui}/swagger-ui.css">
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="https://unpkg.com/swagger-ui-dist@{ui}/swagger-ui-bundle.js"></script>
  <script>
    const spec = {spec};
    window.ui = SwaggerUIBundle({{
      spec,
      dom_id: "#swagger-ui",
      deepLinking: true,
      docExpansion: "none",
      tryItOutEnabled: false,
    }});
  </script>
</body>
</html>
"""


def main(fmt: str) -> None:
    spec = app.openapi()
    if fmt == "json":
        sys.stdout.write(json.dumps(spec, indent=2, ensure_ascii=False) + "\n")
    elif fmt == "yaml":
        sys.stdout.write(yaml.safe_dump(spec, sort_keys=False, allow_unicode=True))
    elif fmt == "html":
        sys.stdout.write(HTML_TEMPLATE.format(
            title=spec["info"]["title"],
            version=spec["info"]["version"],
            ui=SWAGGER_UI_VERSION,
            # Escape "</" so the embedded JSON can never close the <script> tag.
            spec=json.dumps(spec, ensure_ascii=False).replace("</", "<\\/"),
        ))
    else:
        raise SystemExit(f"unknown format {fmt!r}: use json, yaml or html")


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "json")
