"""Reusable UI components for the Carmel portal navigation and modules."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
import flet as ft

from portal.theme import GAP, PAGE_PADDING, RADIUS_LG, RADIUS_MD, get_palette, style_input


def module_card(
    name: str,
    title: str,
    description: str,
    icon: str,
    route: str,
    button: str,
    semantic: str,
    colors: dict[str, str],
    on_navigate: Callable[[str], None],
) -> ft.Container:
    """Compact, fully clickable dashboard card for an automation module."""
    return ft.Container(
        col={"xs": 12, "md": 6, "xl": 4},
        padding=16,
        border_radius=RADIUS_LG,
        bgcolor=colors["surface"],
        border=ft.border.all(1, colors["border"]),
        ink=True,
        tooltip=button,
        on_click=lambda _: on_navigate(route),
        content=ft.Row([
            ft.Container(
                ft.Icon(icon, color=colors[semantic], size=22),
                width=44, height=44,
                alignment=ft.alignment.center,
                bgcolor=colors[f"{semantic}_soft"],
                border_radius=RADIUS_MD,
            ),
            ft.Column([
                ft.Text(name, size=16, weight=ft.FontWeight.W_600, color=colors["text"]),
                ft.Text(title, size=12, weight=ft.FontWeight.W_600, color=colors["accent"],
                        max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, tooltip=title),
                # Always reserve two lines, so every card has the same height.
                ft.Container(
                    ft.Text(description, size=12, color=colors["muted"], max_lines=2,
                            overflow=ft.TextOverflow.ELLIPSIS, tooltip=description),
                    height=34, alignment=ft.alignment.top_left,
                ),
            ], spacing=2, tight=True, expand=True),
            ft.Icon(ft.Icons.ARROW_FORWARD_IOS, size=14, color=colors["muted"]),
        ], spacing=14, vertical_alignment=ft.CrossAxisAlignment.CENTER),
    )


def nav_item(
    label: str,
    icon: str,
    route: str,
    current_route: str,
    collapsed: bool,
    colors: dict[str, str],
    on_navigate: Callable[[str], None],
) -> ft.Container:
    """Standard sidebar navigation item."""
    active = current_route == route or (route == "/inventario" and current_route.startswith("/inventario/"))
    return ft.Container(
        ft.Row([
            ft.Icon(icon, color=colors["accent"] if active else colors["muted"], size=19),
            ft.Text(label, size=13, color=colors["text"] if active else colors["muted"],
                    weight=ft.FontWeight.W_600, visible=not collapsed,
                    max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        ], spacing=12, alignment=ft.MainAxisAlignment.CENTER if collapsed else ft.MainAxisAlignment.START),
        height=40,
        padding=ft.padding.symmetric(horizontal=12),
        border_radius=RADIUS_MD,
        tooltip=label,
        ink=True,
        bgcolor=colors["nav_active"] if active else None,
        # A thin accent bar marks the active screen instead of a full outline.
        border=ft.border.only(left=ft.BorderSide(3, colors["accent"] if active else ft.Colors.TRANSPARENT)),
        on_click=lambda _: on_navigate(route),
    )


def page_header(
    colors: dict[str, str],
    category: str,
    title: str,
    subtitle: str = "",
    *,
    tabs: ft.Control | None = None,
    actions: list[ft.Control] | None = None,
) -> ft.Container:
    """One compact band per screen: category and title, optional tabs and actions."""
    heading = ft.Column([
        ft.Text(category, size=10, weight=ft.FontWeight.W_600, color=colors["accent"]),
        ft.Text(title, size=20, weight=ft.FontWeight.W_600, color=colors["text"],
                max_lines=1, overflow=ft.TextOverflow.ELLIPSIS),
        *([ft.Text(subtitle, size=12, color=colors["muted"], max_lines=1,
                   overflow=ft.TextOverflow.ELLIPSIS, tooltip=subtitle)] if subtitle else []),
    ], spacing=0, tight=True)
    # Title and actions share one line on wide screens; actions move below on narrow ones.
    if actions:
        top = ft.ResponsiveRow([
            ft.Container(heading, col={"xs": 12, "lg": 5}),
            ft.Container(
                ft.Row(actions, spacing=8, wrap=True, run_spacing=8,
                       vertical_alignment=ft.CrossAxisAlignment.CENTER),
                col={"xs": 12, "lg": 7}, alignment=ft.alignment.center_right,
            ),
        ], spacing=16, run_spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER)
    else:
        top = heading
    return ft.Container(
        ft.Column([top, *([tabs] if tabs is not None else [])], spacing=8, tight=True),
        padding=ft.padding.symmetric(horizontal=PAGE_PADDING, vertical=12),
        bgcolor=colors["surface"],
        border=ft.border.only(bottom=ft.BorderSide(1, colors["border"])),
    )


def metric_strip(items: list[tuple[str, str, str]], colors: dict[str, str]) -> ft.Container:
    """Thin row of indicators: (label, value, semantic) with a colored value."""
    cells = []
    for label, value, semantic in items:
        cells.append(ft.Container(
            ft.Column([
                ft.Text(label, size=11, color=colors["muted"], max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS, tooltip=label),
                ft.Text(value, size=18, weight=ft.FontWeight.W_600, color=colors.get(semantic, colors["text"])),
            ], spacing=0, tight=True),
            col={"xs": 6, "sm": 4, "md": max(2, 12 // max(1, len(items)))},
            padding=ft.padding.symmetric(horizontal=14, vertical=8),
            border=ft.border.only(left=ft.BorderSide(3, colors.get(semantic, colors["border"]))),
        ))
    return ft.Container(
        ft.ResponsiveRow(cells, spacing=0, run_spacing=6),
        bgcolor=colors["surface"],
        border=ft.border.all(1, colors["border"]),
        border_radius=RADIUS_LG,
        padding=ft.padding.symmetric(vertical=6, horizontal=6),
    )


def button_style() -> ft.ButtonStyle:
    """A new style per button: Flet writes a button's bgcolor/color into the style it receives."""
    return ft.ButtonStyle(shape=ft.RoundedRectangleBorder(radius=RADIUS_MD), elevation=0,
                          padding=ft.padding.symmetric(horizontal=14))


def status_line(message: str, error: bool, colors: dict[str, str]) -> ft.Row:
    """One small line for the last query result or a validation warning."""
    return ft.Row([
        ft.Icon(ft.Icons.ERROR_OUTLINE if error else ft.Icons.INFO_OUTLINE, size=15,
                color=colors["warning"] if error else colors["muted"]),
        ft.Text(message, size=12, color=colors["warning"] if error else colors["muted"],
                weight=ft.FontWeight.W_500, expand=True),
    ], spacing=6)


def filter_bar(
    controls: list[ft.Control],
    colors: dict[str, str],
    *,
    note: ft.Control | None = None,
) -> ft.Container:
    """Existing filter fields side by side; callers keep their own `col` sizes."""
    return ft.Container(
        ft.Column([
            ft.ResponsiveRow(controls, spacing=GAP, run_spacing=GAP,
                             vertical_alignment=ft.CrossAxisAlignment.CENTER),
            *([note] if note is not None else []),
        ], spacing=8, tight=True),
        bgcolor=colors["surface"],
        border=ft.border.all(1, colors["border"]),
        border_radius=RADIUS_LG,
        padding=GAP,
    )


def date_picker_field(
    page: ft.Page,
    label: str,
    initial_date: date,
    icon: str,
    on_change: Callable[[date], None],
    *,
    first_date: date = date(2020, 1, 1),
    last_date: date | None = None,
    expand: bool = True,
    col: dict | None = None,
) -> tuple[ft.TextField, ft.DatePicker]:
    """Create a paired TextField and DatePicker with standard Carmel date formatting."""
    today = date.today()
    max_date = last_date or date(today.year + 1, 12, 31)

    field = ft.TextField(
        label=label,
        value=initial_date.strftime("%d/%m/%Y"),
        read_only=True,
        prefix=ft.Icon(icon),
        expand=expand,
        col=col,
    )

    def handle_change(event: ft.ControlEvent) -> None:
        val = event.control.value
        selected = val.date() if hasattr(val, "date") else val
        field.value = selected.strftime("%d/%m/%Y")
        field.update()
        on_change(selected)

    picker = ft.DatePicker(
        value=initial_date,
        first_date=first_date,
        last_date=max_date,
        on_change=handle_change,
    )

    field.on_click = lambda _: page.open(picker)
    return field, picker
