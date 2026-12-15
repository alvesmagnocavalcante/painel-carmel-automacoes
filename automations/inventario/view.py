"""Shared inventory view contract and navigation; no data loading."""

from dataclasses import dataclass
from typing import Callable

import flet as ft

from portal.components import page_header
from portal.theme import RADIUS_SM, panel_text

TABLE_HEIGHT = 420  # smallest scroll window used when the screen is short
EMPTY_HEIGHT = 150  # compact placeholder; never reserve a full table's height for nothing


def table_height(page, rows: int, row_height: int = 60, header: int = 56) -> int:
    """Fit a table to its rows and to the screen.

    Sized from the loaded data, not from the active filter, so the page does not
    jump when a filter changes. Scrolls inside the table only when it is taller
    than the screen allows.
    """
    available = page.height if isinstance(page.height, (int, float)) and page.height else 900
    ceiling = max(TABLE_HEIGHT, int(available) - 300)
    return max(EMPTY_HEIGHT, min(ceiling, header + rows * row_height + 16))


def empty_state(content: ft.Control) -> ft.Container:
    return ft.Container(content, height=EMPTY_HEIGHT, alignment=ft.alignment.center, padding=ft.padding.all(16))


@dataclass(frozen=True)
class InventoryView:
    control: ft.Column
    apply_theme: Callable[[bool], None]
    resize: Callable[[], bool]


def inventory_navigation(page, colors, *, financial=False, action_plan=False):
    buttons = []
    for label, icon, route, active in (
        ("Contagem de itens", ft.Icons.INVENTORY_2_OUTLINED, "/inventario", not financial and not action_plan),
        ("Impacto financeiro", ft.Icons.ACCOUNT_BALANCE_OUTLINED, "/inventario/financeiro", financial),
        ("Plano de ação", ft.Icons.CHECKLIST_OUTLINED, "/inventario/plano-acao", action_plan),
    ):
        buttons.append(ft.TextButton(
            label, icon=icon, height=34,
            icon_color=colors["accent"] if active else colors["muted"],
            style=ft.ButtonStyle(
                color=colors["text"] if active else colors["muted"],
                bgcolor=colors["soft"] if active else ft.Colors.TRANSPARENT,
                shape=ft.RoundedRectangleBorder(radius=RADIUS_SM),
                padding=ft.padding.symmetric(horizontal=12, vertical=6),
                text_style=ft.TextStyle(size=13, weight=ft.FontWeight.W_600),
            ),
            on_click=lambda _, destination=route: page.go(destination),
        ))
    return ft.Row(buttons, spacing=4, run_spacing=4, wrap=True, alignment=ft.MainAxisAlignment.START)


def inventory_header(
    page,
    colors,
    title: str,
    subtitle: str,
    category: str = "INVENTÁRIO • ALMOXARIFADO",
    *,
    financial: bool = False,
    action_plan: bool = False,
    actions: list[ft.Control] | None = None,
) -> ft.Container:
    return page_header(
        colors, category, title, subtitle,
        tabs=inventory_navigation(page, colors, financial=financial, action_plan=action_plan),
        actions=actions,
    )
