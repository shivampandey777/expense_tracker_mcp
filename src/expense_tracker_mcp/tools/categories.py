"""MCP tool exposing the canonical expense category and subcategory taxonomy."""

from __future__ import annotations

from fastmcp import FastMCP
from pydantic import BaseModel

from ..domain.categories import category_catalog
from .common import ToolGuards, tool_errors


class CategoryOut(BaseModel):
    category: str
    description: str
    subcategories: list[str]


class CategoryCatalogOut(BaseModel):
    categories: list[CategoryOut]


def register_category_tools(
    mcp: FastMCP,
    *,
    provider: str,
    guards: ToolGuards,
) -> None:
    @mcp.tool
    async def get_categories() -> CategoryCatalogOut:
        """List the canonical expense categories and their subcategories.

        Use this before recording or updating expenses when unsure which
        category/subcategory to use, or when the user asks what categories are
        available. Every expense is stored under one of these canonical category
        names so summaries and trends stay consistent; common aliases such as
        'Food & Dining' or 'transportation' are mapped automatically.
        """
        await guards.resolve_identity(provider=provider)
        with tool_errors():
            return CategoryCatalogOut(
                categories=[
                    CategoryOut(
                        category=item["category"],
                        description=item["description"],
                        subcategories=item["subcategories"],
                    )
                    for item in category_catalog()
                ]
            )
