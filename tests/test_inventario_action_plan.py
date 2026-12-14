"""Offline contract, persistence, UI, export and download regressions."""

import asyncio
import json
from dataclasses import replace
from datetime import date
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError, URLError

import flet as ft
from openpyxl import load_workbook

from automations.inventario.action_plan import ActionStore, AuditApi, ManualFields, actions_from_response
from automations.inventario.action_export import export_actions_excel, export_actions_pdf
from automations.inventario.action_panel import main
from tests.test_inventario import walk


def payload():
    item = {"hotel": "Carmel Wind", "data": "30/07/2026", "pontos_de_melhoria": "Organizar uniformes.\nRevisar cadastro.",
            "carimbo_de_data_hora": "17/08/2026 13:16:19", "endereco_de_e_mail": "auditor@example.test"}
    return {"columns": [{"key": key, "label": key} for key in item], "items": [item], "total": 1}


def action():
    return actions_from_response(payload(), "http://localhost/api/auditorias")[0]


class ActionPlanTests(TestCase):
    def test_shared_audit_answers_are_exported_once_for_distinct_items(self):
        data = payload()
        data["columns"].append({"key": "itens", "label": "Se sim, informar os itens duplicados"})
        data["items"][0]["itens"] = "cod - 2050331\ncod - 2050133"
        audit = actions_from_response(data, "source")[0]
        with TemporaryDirectory() as folder:
            store = ActionStore(Path(folder) / "actions.sqlite3")
            store.sync((audit,))
            actions = store.list()
            self.assertEqual([item.improvement for item in actions], ["cod - 2050331", "cod - 2050133"])
            book = load_workbook(BytesIO(export_actions_excel(actions)))
            try:
                sheet = book["Plano de Ação"]
                self.assertIn("cod - 2050331\ncod - 2050133", sheet["N9"].value)
                self.assertIsNone(sheet["N10"].value)
            finally:
                book.close()
            import pypdfium2 as pdfium
            with pdfium.PdfDocument(export_actions_pdf(actions)) as document:
                self.assertEqual(len(document), 2)
                pages = [document[index].get_textpage().get_text_range() for index in range(len(document))]
                self.assertIn("cod - 2050331", pages[0])
                self.assertIn("cod - 2050133", pages[0])
                self.assertIn("Respostas da auditoria", pages[1])
                self.assertNotIn("Se sim, informar os itens duplicados", pages[1])

    def test_pdf_keeps_full_audit_answers_together_after_the_actions(self):
        import pypdfium2 as pdfium

        details = tuple((f"Pergunta {number}", "Sim") for number in range(12)) + (
            ("Comentários", "\n".join("Divergência no inventário; conferir nota fiscal e cadastro."
                                      for _ in range(10))),
            ("Fotos", "https://drive.example.test/auditoria"),
        )
        actions = tuple(replace(action(), id=str(number), parent_id="audit", improvement=f"Item {number}",
                                details=details) for number in range(4))
        with pdfium.PdfDocument(export_actions_pdf(actions)) as document:
            self.assertEqual(len(document), 2)
            pages = [document[index].get_textpage().get_text_range() for index in range(len(document))]
        self.assertTrue(all(f"Item {number}" in pages[0] for number in range(4)))
        self.assertIn("Comentários", pages[1])
        self.assertIn("Fotos", pages[1])

    def test_each_reported_item_has_independent_persistent_action(self):
        data = payload()
        data["columns"] += [
            {"key": "unidades", "label": "Foram identificados itens com unidade diferente?"},
            {"key": "quais_unidades", "label": "Se sim, informar os itens com unidade diferente"},
            {"key": "duplicados", "label": "Foram identificados itens duplicados?"},
            {"key": "quais_duplicados", "label": "Se sim, informar os itens duplicados"},
            {"key": "sem_itens", "label": "Se sim, informar os itens não usados"},
        ]
        data["items"][0].update(unidades="Sim", quais_unidades="Essencias Eucalipto\nTintas Guache",
                                duplicados="Sim", quais_duplicados="Mel de Engenho - Melaço de Cana\nVinho branco Morande",
                                sem_itens="Não se aplica")
        audit = actions_from_response(data, "source")[0]
        with TemporaryDirectory() as folder:
            store = ActionStore(Path(folder) / "actions.sqlite3")
            store.sync((audit,))
            items = store.list()
            self.assertEqual([item.improvement for item in items], [
                "Essencias Eucalipto", "Tintas Guache", "Mel de Engenho - Melaço de Cana", "Vinho branco Morande"])
            self.assertTrue(all(item.parent_id == audit.id for item in items))
            page = MagicMock(web=True)
            view = main(page, store=store, provider=MagicMock())
            page.update.side_effect = lambda: view.control._build_add_commands()
            load = next(c for c in walk(view.control) if isinstance(c, ft.OutlinedButton) and c.text == "Carregar salvos")
            asyncio.run(load.on_click(None))
            grid = next(c for c in walk(view.control) if isinstance(c, ft.DataTable))
            self.assertEqual(len(grid.rows), 4)
            grid.rows[1].cells[-1].content.on_click(None)
            dialog = page.open.call_args.args[0]
            form = {c.label: c for c in walk(dialog) if isinstance(c, ft.TextField)}
            form["Responsável"].value = "Bruna"
            asyncio.run(dialog.actions[-1].on_click(None))
            self.assertEqual(store.list()[1].manual.responsible, "Bruna")
            self.assertEqual(store.list()[0].manual.responsible, "")
            store.save(items[0], ManualFields(how="Corrigir unidade", responsible="Ana", progress=25))
            self.assertEqual(store.list()[0].manual.how, "Corrigir unidade")
            self.assertEqual(store.list()[1].manual.how, "")
            store.sync((audit,))
            self.assertEqual(len(store.list()), 4)
            self.assertEqual(store.list()[0].manual.responsible, "Ana")
            with self.assertRaisesRegex(ValueError, "outra sessão"):
                store.save(items[0], ManualFields(how="Conflito"))
            changed = payload()
            changed["columns"] = data["columns"]
            changed["items"][0].update(unidades="Sim", quais_unidades="Tintas Guache",
                                       duplicados="Sim", quais_duplicados="Mel de Engenho - Melaço de Cana\nVinho branco Morande")
            store.sync(actions_from_response(changed, "source"))
            self.assertTrue(any(item.improvement.startswith("[Item removido da resposta] Essencias Eucalipto")
                                and item.manual.responsible == "Ana" for item in store.list()))
            book = load_workbook(BytesIO(export_actions_excel(store.list())))
            try:
                self.assertEqual(book["Plano de Ação"]["C12"].value, "Vinho branco Morande")
            finally:
                book.close()

    def test_default_api_initializes_without_optional_environment_variables(self):
        with patch.dict("os.environ", {}, clear=True), patch("automations.inventario.action_plan.load_environment"):
            api = AuditApi()
        self.assertEqual(api.url, "https://api-relatorio-auditoria-inventario-387905886048.europe-west1.run.app/api/auditorias")
        self.assertEqual(api.source_id, "http://127.0.0.1:8001/api/auditorias")

    def test_api_mapping_stable_when_rows_move_and_updates_do_not_change_identity(self):
        original = payload()
        mapped = actions_from_response(original, "source")
        original["values"] = {"999": original["items"][0]}
        original["items"][0]["pontos_de_melhoria"] = "Correção do texto de melhoria"
        updated = actions_from_response(original, "source")
        self.assertEqual(mapped[0].id, updated[0].id)
        self.assertNotEqual(mapped[0].improvement, updated[0].improvement)
        self.assertNotEqual(mapped[0].id, actions_from_response(original, "another source")[0].id)
        original["items"][0]["pontos_de_melhoria"] = " "
        kept = actions_from_response(original, "source")
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].improvement, "")

    def test_form_answers_are_imported_with_unambiguous_labels_and_persisted(self):
        data = payload()
        data["columns"] += [{"key": "fotos", "label": "Fotos"}, {"key": "organizado", "label": "Organizado?"},
                            {"key": "comentarios", "label": "Comentários:"}, {"key": "organizado_2", "label": "Organizado?"},
                            {"key": "comentarios_2", "label": "Comentários:"}, {"key": "vazio", "label": "Vazio"}]
        data["items"][0].update(fotos="https://drive.test/1", organizado="Sim", comentarios="ok",
                                organizado_2="Não", comentarios_2="ruim", vazio="  ")
        received = actions_from_response(data, "source")[0]
        details = dict(received.details)
        self.assertEqual(details["Fotos"], "https://drive.test/1")
        self.assertEqual(details["Organizado? — Comentários:"], "ok")
        self.assertEqual(details["Organizado? (2) — Comentários:"], "ruim")
        self.assertEqual(details["endereco_de_e_mail"], "auditor@example.test")
        self.assertNotIn("Vazio", details)
        with TemporaryDirectory() as folder:
            store = ActionStore(Path(folder) / "plan.sqlite3")
            store.sync((received,))
            self.assertEqual(store.list()[0].details, received.details)

    def test_store_created_before_answers_existed_is_migrated(self):
        import sqlite3
        with TemporaryDirectory() as folder:
            path = Path(folder) / "old.sqlite3"
            old = sqlite3.connect(path)
            with old:
                old.execute("""CREATE TABLE actions (id TEXT PRIMARY KEY, hotel TEXT NOT NULL, inventory_date TEXT NOT NULL,
                    improvement TEXT NOT NULL, source_date TEXT NOT NULL, manual TEXT NOT NULL DEFAULT '{}',
                    revision INTEGER NOT NULL DEFAULT 0, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
                old.execute("INSERT INTO actions(id,hotel,inventory_date,improvement,source_date) VALUES('1','H','d','i','s')")
            old.close()
            store = ActionStore(path)
            self.assertEqual(store.list()[0].details, ())
            store.sync((replace(action(), id="1"),))
            self.assertTrue(store.list()[0].details)

    def test_invalid_or_duplicate_api_response_is_rejected(self):
        for invalid in ({}, {"items": []}, {"columns": [], "items": payload()["items"]}):
            with self.assertRaises(ValueError):
                actions_from_response(invalid, "source")
        data = payload()
        data["items"].append(data["items"][0].copy())
        with self.assertRaisesRegex(ValueError, "duplicada"):
            actions_from_response(data, "source")
        self.assertEqual(actions_from_response({"items": [], "columns": []}, "source"), ())

    def test_http_client_actually_requests_endpoint_and_hides_errors(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(payload()).encode()
        with patch("automations.inventario.action_plan.urlopen", return_value=response) as request:
            self.assertEqual(len(AuditApi("http://127.0.0.1:8001/api/auditorias").fetch()), 1)
        self.assertEqual(request.call_args.args[0].full_url, "http://127.0.0.1:8001/api/auditorias")
        self.assertEqual(request.call_args.kwargs["timeout"], 30)
        response.__exit__.assert_called_once()
        for error, message in ((HTTPError("url", 503, "secret", {}, None), "HTTP 503"),
                               (URLError("secret"), "Não foi possível")):
            with patch("automations.inventario.action_plan.urlopen", side_effect=error):
                with self.assertRaisesRegex(RuntimeError, message) as raised:
                    AuditApi().fetch()
                self.assertNotIn("secret", str(raised.exception))
        with self.assertRaises(ValueError):
            AuditApi("http://remote.example.test/api").fetch()

    def test_cloud_api_base_url_and_saved_identity_are_compatible_with_local_api(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = json.dumps(payload()).encode()
        with patch("automations.inventario.action_plan.urlopen", return_value=response) as request, \
             patch.dict("os.environ", {"INVENTARIO_AUDITORIA_SOURCE_ID": "http://127.0.0.1:8001/api/auditorias"}):
            cloud = AuditApi("https://api.example.test/")
            received = cloud.fetch()
            self.assertEqual(cloud.url, "https://api.example.test/api/auditorias")
            self.assertEqual(received[0].id, actions_from_response(payload(), "http://127.0.0.1:8001/api/auditorias")[0].id)
            self.assertEqual(request.call_args.args[0].full_url, cloud.url)
            explicit = AuditApi("https://api.example.test/api/auditorias")
            self.assertEqual(explicit.fetch()[0].id, received[0].id)

    def test_manual_fields_dates_progress_and_status(self):
        today = date(2026, 10, 22)
        self.assertEqual(ManualFields().status(today), "Não iniciada")
        self.assertEqual(ManualFields(start="01/10/2026").status(today), "Em andamento")
        self.assertEqual(ManualFields(due="20/10/2026").status(today), "Atrasada")
        self.assertEqual(ManualFields(due="20/10/2026", revised="30/10/2026").status(today), "Replanejada")
        self.assertEqual(ManualFields(progress=100).status(today), "Concluída")
        for invalid in (ManualFields(progress=101), ManualFields(start="x"),
                        ManualFields(start="22/10/2026", due="21/10/2026"),
                        ManualFields(completed="22/10/2026", progress=10)):
            with self.assertRaises(ValueError):
                invalid.validate()

    def test_invalid_json_and_oversize_responses_are_rejected(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"invalid json"
        with patch("automations.inventario.action_plan.urlopen", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "JSON"):
                AuditApi().fetch()
        response.__enter__.return_value.read.return_value = b"123456"
        with patch("automations.inventario.action_plan.urlopen", return_value=response), \
             patch("automations.inventario.action_plan.MAX_RESPONSE_BYTES", 5):
            with self.assertRaisesRegex(ValueError, "8 MB"):
                AuditApi().fetch()

    def test_store_import_is_atomic_and_no_file_is_created_by_panel_construction(self):
        import sqlite3
        with TemporaryDirectory() as folder:
            path = Path(folder) / "store.sqlite3"
            store = ActionStore(path)
            main(MagicMock(web=True), store=store, provider=MagicMock())
            self.assertFalse(path.exists())
            with self.assertRaises(sqlite3.IntegrityError):
                store.sync((action(), replace(action(), id="bad", hotel=None)))
            self.assertEqual(store.list(), ())

    def test_sqlite_survives_restart_sync_keeps_manual_and_conflicts_are_rejected(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "actions.sqlite3"
            first = ActionStore(path)
            first.sync((action(),))
            first.save(first.list()[0], ManualFields(how="Organizar por setor", responsible="Responsável", progress=20))
            restarted = ActionStore(path)
            restarted.sync((replace(action(), improvement="Texto atualizado da API"),))
            saved = restarted.list()[0]
            self.assertEqual(saved.manual.how, "Organizar por setor")
            self.assertEqual(saved.improvement, "Texto atualizado da API")
            self.assertEqual(saved.revision, 1)
            self.assertEqual(len(restarted.list()), 1)
            with self.assertRaisesRegex(ValueError, "outra sessão"):
                restarted.save(action(), ManualFields())
            restarted.sync(())
            self.assertEqual(len(restarted.list()), 1)

    def test_excel_types_formulas_and_input_injection(self):
        item = replace(action(), hotel="=1+1", manual=ManualFields(how="=HYPERLINK(\"x\")", responsible="Nome",
            start="01/10/2026", due="30/10/2026", progress=50, notes="@texto"))
        book = load_workbook(BytesIO(export_actions_excel((item,))))
        try:
            sheet = book.active
            self.assertEqual(sheet["A9"].data_type, "s")
            self.assertEqual(sheet["D9"].data_type, "s")
            self.assertEqual(sheet["J9"].value, .5)
            self.assertEqual(sheet["J9"].number_format, "0%")
            self.assertEqual(sheet["F9"].value.date(), date(2026, 10, 1))
            self.assertEqual(sheet["L9"].data_type, "f")
            self.assertIn('"Concluída"', sheet["L9"].value)
            self.assertEqual(sheet.freeze_panes, "C9")
            self.assertEqual(sheet.auto_filter.ref, "A8:N9")
            self.assertEqual(sheet["C9"].value, item.improvement)
            self.assertEqual(sheet["P1"].value, "=TODAY()")
            self.assertTrue(book.calculation.fullCalcOnLoad)
        finally:
            book.close()

    def test_pdf_is_readable_and_long_text_spans_pages_without_loss(self):
        import pypdfium2 as pdfium
        item = replace(action(), improvement=("Melhoria com acentos e detalhes. " * 700) + "MARCADOR FINAL",
                       manual=ManualFields(how="<b>Texto literal</b> & instruções", progress=20))
        content = export_actions_pdf((item,))
        self.assertTrue(content.startswith(b"%PDF-"))
        with pdfium.PdfDocument(content) as document:
            self.assertGreater(len(document), 1)
            pages = []
            for index in range(len(document)):
                page = document[index]
                textpage = page.get_textpage()
                pages.append(textpage.get_text_range())
                textpage.close()
                page.close()
            self.assertIn("MARCADOR FINAL", " ".join(pages))
            self.assertIn("Texto literal", " ".join(pages))

    def test_period_filter_separates_two_inventories_of_the_same_month(self):
        data = payload()
        early = data["items"][0] | {"data": "02/11/2026", "carimbo_de_data_hora": "03/11/2026 10:00:00"}
        late = data["items"][0] | {"data": "28/11/2026", "carimbo_de_data_hora": "29/11/2026 10:00:00"}
        data["items"] = [early, late]
        with TemporaryDirectory() as folder:
            store = ActionStore(Path(folder) / "actions.sqlite3")
            source = MagicMock()
            source.fetch.return_value = actions_from_response(data, "source")
            page, download = MagicMock(web=True), MagicMock(return_value="/downloads/file")
            view = main(page, download_file=download, provider=source, store=store)
            page.update.side_effect = lambda: view.control._build_add_commands()
            asyncio.run(next(c for c in walk(view.control) if isinstance(c, ft.ElevatedButton)).on_click(None))
            rows = lambda: len(next(c for c in walk(view.control) if isinstance(c, ft.DataTable)).rows)
            self.assertEqual(rows(), 2)
            flag = next(c for c in walk(view.control) if isinstance(c, ft.Checkbox))
            fields = {c.label: c for c in walk(view.control) if isinstance(c, ft.TextField)}
            flag.value = True
            fields["Data inicial"].value, fields["Data final"].value = "01/11/2026", "05/11/2026"
            flag.on_change(None)
            self.assertEqual(rows(), 1)
            button = next(c for c in walk(view.control) if isinstance(c, ft.OutlinedButton) and c.text == "Baixar Excel")
            asyncio.run(button.on_click(None))
            self.assertEqual(download.call_args.args[1], "plano-acao-inventario-20261101-20261105.xlsx")
            sheet = load_workbook(BytesIO(export_actions_excel(
                store.list()[:1], "Período: 01/11/2026 a 05/11/2026"))).active
            self.assertIn("Período: 01/11/2026 a 05/11/2026", sheet["A2"].value)
            fields["Data inicial"].value = "10/11/2026"  # start after end: nothing is shown or exported
            fields["Data inicial"].on_change(None)
            self.assertFalse(any(isinstance(c, ft.DataTable) for c in walk(view.control)))
            self.assertTrue(button.disabled)
            flag.value = False
            flag.on_change(None)
            self.assertEqual(rows(), 2)

    def test_ui_http_sync_save_reload_filter_and_both_downloads(self):
        with TemporaryDirectory() as folder:
            store = ActionStore(Path(folder) / "actions.sqlite3")
            source = MagicMock()
            source.fetch.return_value = (action(), replace(action(), id="second", hotel="Magna"))
            page, download = MagicMock(web=True), MagicMock(return_value="/downloads/file")
            view = main(page, download_file=download, provider=source, store=store)
            page.update.side_effect = lambda: view.control._build_add_commands()
            source.fetch.assert_not_called()
            refresh = next(c for c in walk(view.control) if isinstance(c, ft.ElevatedButton))
            asyncio.run(refresh.on_click(None))
            grid = next(c for c in walk(view.control) if isinstance(c, ft.DataTable))
            edit = grid.rows[0].cells[-1].content
            edit.on_click(None)
            dialog = page.open.call_args.args[0]
            fields = {c.label: c for c in walk(dialog) if isinstance(c, ft.TextField)}
            fields["Como?"].value, fields["% concluído"].value = "Plano manual", "25"
            asyncio.run(dialog.actions[-1].on_click(None))
            self.assertEqual(store.list()[0].manual.how, "Plano manual")
            asyncio.run(refresh.on_click(None))
            self.assertEqual(store.list()[0].manual.how, "Plano manual")
            company = next(c for c in walk(view.control) if isinstance(c, ft.Dropdown) and c.label == "Hotel")
            company.value = "Carmel Wind"
            company.on_change(None)
            view.apply_theme(False)
            for label, suffix in (("Baixar Excel", ".xlsx"), ("Baixar PDF", ".pdf")):
                button = next(c for c in walk(view.control) if isinstance(c, ft.OutlinedButton) and c.text == label)
                asyncio.run(button.on_click(None))
                self.assertTrue(download.call_args.args[1].endswith(suffix))
            self.assertEqual(len(next(c for c in walk(view.control) if isinstance(c, ft.DataTable)).rows), 1)
            source.fetch.side_effect = RuntimeError("API indisponível")
            with patch("automations.inventario.action_panel.logging.getLogger"):
                asyncio.run(refresh.on_click(None))
            self.assertTrue(any(isinstance(c, ft.DataTable) for c in walk(view.control)))
            second = main(page, provider=source, store=ActionStore(store.path))
            load = next(c for c in walk(second.control) if isinstance(c, ft.OutlinedButton) and c.text == "Carregar salvos")
            asyncio.run(load.on_click(None))
            self.assertEqual(len(next(c for c in walk(second.control) if isinstance(c, ft.DataTable)).rows), 2)

    def test_export_downloads_are_single_use_and_route_is_served(self):
        from fastapi.testclient import TestClient
        from portal.web import Downloads, create_app
        store = Downloads()
        path = store.issue_file(export_actions_pdf((action(),)), "plano.pdf")
        with patch("portal.web.Downloads", return_value=store), TestClient(create_app()) as client:
            self.assertEqual(client.get("/inventario/plano-acao").status_code, 200)
            response = client.get(path)
            self.assertTrue(response.content.startswith(b"%PDF-"))
            self.assertEqual(response.headers["cache-control"], "no-store")
            self.assertEqual(client.get(path).status_code, 404)

    def test_portal_action_route_and_theme_preserve_loaded_data(self):
        from portal.app import main as portal
        with TemporaryDirectory() as folder:
            store = ActionStore(Path(folder) / "store.sqlite3")
            page = MagicMock(web=True, route="/inventario/plano-acao")
            roots = []
            page.add.side_effect = lambda *items: roots.extend(items)
            with patch("automations.inventario.action_panel.ActionStore", return_value=store), \
                 patch("automations.inventario.action_panel.AuditApi") as source:
                source.return_value.fetch.return_value = (action(),)
                portal(page, MagicMock(), MagicMock())
                sidebar, body = roots[0].controls
                original = body.content
                refresh = next(c for c in walk(body) if isinstance(c, ft.ElevatedButton))
                asyncio.run(refresh.on_click(None))
                toggle = next(c for c in walk(sidebar) if isinstance(c, ft.TextButton) and c.text == "Modo claro")
                toggle.on_click(None)
                page.route = "/bordero"
                page.on_route_change(None)
                page.route = "/inventario/plano-acao"
                page.on_route_change(None)
                self.assertIs(body.content, original)
                self.assertTrue(any(isinstance(c, ft.DataTable) for c in walk(body)))
                source.return_value.fetch.assert_called_once()
