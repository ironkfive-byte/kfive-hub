# -*- coding: utf-8 -*-
from __future__ import annotations

from typing import Dict, Type

from core.base_parser import BaseParser, ParserError
from parsers.cafe24_parser import Cafe24CommonParser
from parsers.ktown4u import Ktown4uParser
from parsers.makestar import MakestarParser

# 향후 판매처 확장 시 여기에 1줄만 추가 (카페24/고도몰/메이크샵 계열은 'cafe24' 그대로 사용)
PARSER_REGISTRY: Dict[str, Type[BaseParser]] = {
    "cafe24": Cafe24CommonParser,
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
