# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Dict, Type

from core.base_parser import BaseParser, ParserError
from parsers.cafe24_parser import Cafe24CommonParser
from parsers.everline_parser import EverlineParser
from parsers.ktown4u import Ktown4uParser
from parsers.makestar import MakestarParser

PARSER_REGISTRY: Dict[str, Type[BaseParser]] = {
    "cafe24": Cafe24CommonParser,
    "everline": EverlineParser,
    "makestar": MakestarParser,
    "ktown4u": Ktown4uParser,
}


def get_parser(site_config: dict, global_settings: dict) -> BaseParser:
    parser_type = (site_config.get("parser_type") or "").strip().lower()
    parser_cls = PARSER_REGISTRY.get(parser_type)
    if not parser_cls:
        raise ParserError(
            f"[{site_config.get('store_name', 'Unknown')}] 지원하지 않는 parser_type: '{parser_type}'"
        )
    return parser_cls(site_config, global_settings)
