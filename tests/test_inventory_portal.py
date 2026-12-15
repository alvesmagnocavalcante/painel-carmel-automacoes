"""Portal restrito ao Inventário: só as telas do Inventário, sem acesso aos outros módulos."""

import os
import sys
from unittest import TestCase
from unittest.mock import MagicMock, patch

import flet as ft

from portal.inventory_app import main
from portal.web import PORTALS, selected_portal


def walk(control):
    yield control
    content = getattr(control, "content", None)
    if isinstance(content, ft.Control):
        yield from walk(content)
    for child in getattr(control, "controls", []) or []:
        yield from walk(child)


def build(route):
    page = MagicMock(web=True, route=route, width=1440)
    roots = []
    page.add.side_effect = lambda *items: roots.extend(items)
    with patch("automations.inventario.panel.SqlInventoryProvider") as counts, \
            patch("automations.inventario.financial_panel.SqlFinancialInventoryProvider") as financial:
        main(page, MagicMock())
    counts.return_value.fetch.assert_not_called()
    financial.return_value.fetch.assert_not_called()
    return page, roots[0]


class InventoryPortalTests(TestCase):
    def test_opens_the_three_inventory_screens(self):
        for route, title in (("/inventario", "Conferência de inventário físico"),
                             ("/inventario/financeiro", "Impacto financeiro do inventário"),
                             ("/inventario/plano-acao", "Plano de ação do inventário")):
            page, root = build(route)
            top_bar, body = root.controls
            self.assertTrue(any(isinstance(item, ft.Text) and item.value == title for item in walk(body)))
            self.assertTrue(root._build_add_commands())
            self.assertEqual(page.title, "Carmel • Inventário")

    def test_other_modules_are_not_reachable(self):
        for route in ("/", "/bordero", "/cartoes", "/flash", "/dda"):
            page, _ = build(route)
            page.go.assert_called_with("/inventario")
        module = sys.modules["portal.inventory_app"].__dict__
        for builder in ("build_bordero", "build_cards", "build_flash", "build_dda"):
            self.assertNotIn(builder, module)

    def test_theme_toggle_updates_the_screens(self):
        page, root = build("/inventario")
        toggle = next(item for item in walk(root.controls[0]) if isinstance(item, ft.TextButton))
        self.assertEqual(toggle.text, "Modo claro")
        toggle.on_click(None)
        self.assertEqual(page.theme_mode, ft.ThemeMode.LIGHT)
        toggle = next(item for item in walk(root.controls[0]) if isinstance(item, ft.TextButton))
        self.assertEqual(toggle.text, "Modo escuro")

    def test_server_selects_portal_and_default_port(self):
        with patch.dict(os.environ, {"PORTAL_APP": "inventario"}):
            self.assertEqual(selected_portal(), "inventario")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("PORTAL_APP", None)
            self.assertEqual(selected_portal(), "financeiro")
        with patch.dict(os.environ, {"PORTAL_APP": "outro"}), self.assertRaises(SystemExit):
            selected_portal()
        self.assertEqual(PORTALS, {"financeiro": 8550, "inventario": 8551})

    def test_inventory_app_serves_assets_and_downloads(self):
        from fastapi.testclient import TestClient
        from portal.web import create_app

        with TestClient(create_app("inventario")) as client:
            self.assertEqual(client.get("/carmel-logo.png").status_code, 200)
            self.assertEqual(client.get("/downloads/inexistente").status_code, 404)
