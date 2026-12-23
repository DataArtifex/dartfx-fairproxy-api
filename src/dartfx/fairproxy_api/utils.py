import json
import re
from typing import Any

import uritools
from fastapi import HTTPException, Request

from .models import Platform, ResourceInfo


def serialize_ddi_lifecycle_output(output: Any, version: str, fmt: str | None = None) -> tuple[str, str]:
    """Serialize a DDI-Lifecycle model or XML string to ``json`` or ``xml``."""
    norm_fmt = (fmt or ("xml" if version.strip().startswith("3") else "json")).strip().lower()
    if norm_fmt not in {"json", "xml"}:
        raise HTTPException(status_code=406, detail="DDI-Lifecycle format must be 'json' or 'xml'.")
    if version.strip().startswith("3") and norm_fmt == "json":
        raise HTTPException(status_code=406, detail="DDI-Lifecycle 3.3 only supports 'xml' format.")

    if isinstance(output, str):
        return output, "application/xml"

    if norm_fmt == "xml":
        if hasattr(output, "to_xml"):
            xml_str = str(output.to_xml())
            try:
                from lxml import etree  # type: ignore[import-untyped]

                parser = etree.XMLParser(remove_blank_text=True)
                root = etree.fromstring(xml_str.encode("utf-8"), parser=parser)
                etree.indent(root, space="  ")
                return str(etree.tostring(root, encoding="unicode")), "application/xml"
            except Exception:
                return xml_str, "application/xml"
        raise HTTPException(status_code=500, detail="DDI-Lifecycle output does not support XML serialization.")

    if hasattr(output, "_cogs_type") and hasattr(output, "to_json"):
        return str(output.to_json(indent=2)), "application/json"
    if hasattr(output, "model_dump_json"):
        return str(output.model_dump_json(indent=2, by_alias=True, exclude_none=True)), "application/json"
    return json.dumps(output, indent=2, default=str), "application/json"


def get_rdf_format(request: Request) -> tuple[str, str]:
    """Get RDF serialization format from an HTTP request (content negotiation)."""

    rdf_format = "json-ld"
    mimetype = "application/ld+json"

    # In FastAPI, headers are accessed like a dict
    accept_header = request.headers.get("Accept")
    format_param = request.query_params.get("format")

    if format_param:
        format_param = format_param.lower()
        if format_param in ["json", "json-ld"]:
            rdf_format = "json-ld"
            mimetype = "application/ld+json"
        elif format_param in ["turtle", "ttl"]:
            rdf_format = "turtle"
            mimetype = "text/turtle"
        elif format_param in ["ntriples", "nt"]:
            rdf_format = "ntriples"
            mimetype = "text/plain"
        elif format_param == "pretty-xml":
            rdf_format = "pretty-xml"
            mimetype = "application/xml"
        elif format_param == "n3":
            rdf_format = "n3"
            mimetype = "text/n3"
        elif format_param == "trig":
            rdf_format = "trig"
            mimetype = "application/trig"
        elif format_param == "xml":
            rdf_format = "xml"
            mimetype = "application/xml"
        else:
            raise HTTPException(
                status_code=406,
                detail=(
                    "Format parameter must be 'json', 'json-ld', 'n3', 'ntriples', 'nt', "
                    "'pretty-xml', 'trig', 'turtle', 'ttl', 'xml'"
                ),
            )
    elif accept_header:
        accept_header = accept_header.lower()
        if "text/turtle" in accept_header:
            rdf_format = "turtle"
            mimetype = "text/turtle"
        elif "application/rdf+xml" in accept_header:
            rdf_format = "xml"
            mimetype = "application/xml"
    return rdf_format, mimetype


def resolve_resource(uri: str) -> ResourceInfo:
    """Infers resources identify and information based on URI"""
    resource_info = ResourceInfo(uri=uri)
    if re.match(r"^https?://.*", uri):
        # URL
        uritools.urisplit(uri)
        raise NotImplementedError("URLs based URI not supported at this time...")
    else:
        # URN
        tokens = uri.split(":")
        if tokens:
            if tokens[0].casefold() == "urn":
                tokens.pop(0)

            if not tokens:
                raise ValueError(f"Malformed URN: {uri}")
            platform_id = tokens.pop(0)
            try:
                platform = Platform[platform_id.upper()]
                resource_info.platform = platform
            except KeyError:
                raise ValueError(f"Unknown platform ID: {platform_id}") from None

            resource_info.host = tokens.pop(0)
            if resource_info.platform == Platform.SOCRATA:
                if len(tokens) == 0:
                    resource_info.type = ResourceInfo.Type.CATALOG
                elif len(tokens) == 1:
                    resource_info.type = ResourceInfo.Type.DATASET
                    resource_info.host_resource_id = tokens[0]
                else:
                    raise ValueError(f"Malformed Socrata URI {uri}")
            elif resource_info.platform == Platform.NADA:
                if len(tokens) == 0:
                    resource_info.type = ResourceInfo.Type.CATALOG
                else:
                    resource_info.type = ResourceInfo.Type.DATASET
                    resource_info.host_resource_id = ":".join(tokens)
            elif resource_info.platform == Platform.DATAVERSE:
                if len(tokens) == 0:
                    resource_info.type = ResourceInfo.Type.CATALOG
                else:
                    resource_info.type = ResourceInfo.Type.DATASET
                    resource_info.host_resource_id = ":".join(tokens)
            elif resource_info.platform == Platform.MTNARDS:
                if len(tokens) == 0:
                    resource_info.type = ResourceInfo.Type.SERVER
                elif len(tokens) == 1:
                    resource_info.type = ResourceInfo.Type.CATALOG
                    resource_info.host_resource_id = tokens[0]
                elif len(tokens) == 2:
                    resource_info.type = ResourceInfo.Type.DATASET
                    resource_info.host_resource_id = ":".join(tokens)
            elif resource_info.platform == Platform.USCENSUS:
                if len(tokens) == 0:
                    resource_info.type = ResourceInfo.Type.CATALOG
                    resource_info.host_resource_id = tokens[0]
                elif len(tokens) == 1:
                    resource_info.type = ResourceInfo.Type.DATASET
                    resource_info.host_resource_id = ":".join(tokens)
            else:
                resource_info.host_resource_id = ":".join(tokens)
        else:
            pass
    return resource_info
