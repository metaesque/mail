"""Unit tests for mxy.mail.core.VarianceResolver SKU baselines and OPSEC."""

import json
from pathlib import Path
import tempfile
import unittest

from mxy.mail import cli  # PackageAudit
from mxy.mail import core  # Paths, ProjectConfig, VarianceResolver


class TestVarianceResolver(unittest.TestCase):
    """Verify Two-Domain OPSEC checks, BoP deltas, v12 finance, and rollups."""

    def _buildConfig(self) -> core.ProjectConfig:
        """Construct an in-memory ProjectConfig with two SKU variants."""
        return core.ProjectConfig.fromDict(
            {
                "project_slug": "hcip",
                "currency": "USD",
                "fx_cad_per_usd": 1.40,
                "package_baselines": {
                    "02A_800VDC_Switchgear_and_OE": {"baseline_usd": 500000},
                    "04A_Commercial_Greenhouse_and_Boilers": {
                        "baseline_usd": 2000000
                    },
                    "08_NVIDIA_Vera_Rubin_DSX_Pod_and_Storage": {
                        "baseline_usd": 4000000
                    },
                },
                "compute_variants": {
                    "default_sku_id": "vera_rubin_nvl72_dsx",
                    "default_sizing_mode": "constant_mw",
                    "modes": {
                        "constant_mw": {
                            "vera_rubin_nvl72_dsx": {
                                "provenance": "spec",
                                "racks": 8,
                                "gpus": 576,
                                "it_mw": 1.2,
                                "bus": "800_vdc",
                                "thermal_grade": "dlc_100_45c",
                                "enclosure": {
                                    "min_crane_t": 130,
                                    "footprint_m2": 45.0,
                                    "rigged_mass_t": 38.0,
                                    "enclosure_count": 1,
                                },
                                "package_baselines_usd": {
                                    "02A_800VDC_Switchgear_and_OE": 500000,
                                    "08_NVIDIA_Vera_Rubin_DSX_Pod_and_Storage": 4000000,
                                },
                                "package_deltas_vs_default_usd": {},
                            },
                            "alt_ac_pod": {
                                "provenance": "quote",
                                "racks": 10,
                                "gpus": 640,
                                "it_mw": 1.2,
                                "bus": "480_vac_50_vdc",
                                "thermal_grade": "dlc_85_air_15",
                                "enclosure": {
                                    "min_crane_t": 150,
                                    "footprint_m2": 55.0,
                                    "rigged_mass_t": 44.0,
                                    "enclosure_count": 2,
                                },
                                "package_baselines_usd": {
                                    "02A_800VDC_Switchgear_and_OE": 650000,
                                    "08_NVIDIA_Vera_Rubin_DSX_Pod_and_Storage": 3600000,
                                },
                                "package_deltas_vs_default_usd": {
                                    "02A_800VDC_Switchgear_and_OE": 150000,
                                    "08_NVIDIA_Vera_Rubin_DSX_Pod_and_Storage": -400000,
                                },
                            },
                        }
                    },
                },
            },
            domain_project="hcip",
        )

    def test_isEnabled(self) -> None:
        """Verify AST span cap, disabled defaults, modes, and SKU lists."""
        auditor = cli.PackageAudit()
        mod_p = auditor.lib_pkg_dir / "core" / "VarianceResolver.py"
        self.assertEqual(auditor.inspectImports(mod_p), [])
        self.assertEqual(auditor.inspectClassSpans(mod_p, strict_span=True), [])

        empty = core.VarianceResolver(
            core.ProjectConfig.defaultForProject("x")
        )
        self.assertFalse(empty.isEnabled())
        self.assertEqual(empty.listSkuIds(), ())

        res = core.VarianceResolver(self._buildConfig())
        self.assertTrue(res.isEnabled())
        self.assertEqual(res.listModes(), ("constant_mw",))
        self.assertEqual(
            res.listSkuIds("constant_mw"),
            ("vera_rubin_nvl72_dsx", "alt_ac_pod"),
        )
        with self.assertRaises(ValueError):
            res.listSkuIds("missing_mode")

    def test_classifyDomain(self) -> None:
        """Verify Two-Domain silo classification and cross-domain rejection."""
        self.assertEqual(
            core.VarianceResolver.classifyDomain("04A_Greenhouse"), "ag_energy"
        )
        self.assertEqual(
            core.VarianceResolver.classifyDomain("08_Pod"), "compute"
        )
        self.assertEqual(
            core.VarianceResolver.classifyDomain("99_Shared"), "shared"
        )
        with self.assertRaises(ValueError):
            core.VarianceResolver.validateOpsec(
                "ag_energy", "Powered by NVIDIA GPU cluster"
            )
        with self.assertRaises(ValueError):
            core.VarianceResolver.validateOpsec(
                "compute", "Heats the Venlo greenhouse"
            )

    def test_resolveBopDeltas(self) -> None:
        """Verify crane deltas, BoP deltas, and OPSEC-safe package baselines."""
        res = core.VarianceResolver(self._buildConfig())
        bop = res.resolveBopDeltas("alt_ac_pod", "constant_mw")
        self.assertEqual(bop["crane_delta_t"], 20)
        self.assertEqual(bop["total_bop_delta_usd"], 150000.0)
        self.assertEqual(bop["total_campus_delta_usd"], -250000.0)

        ag_base = res.resolveBaseline(
            "02A_800VDC_Switchgear_and_OE", "alt_ac_pod"
        )
        self.assertTrue(ag_base["is_compute_sensitive"])
        self.assertEqual(ag_base["delta_vs_default_usd"], 150000.0)
        self.assertEqual(ag_base["baseline_cad"], 910000.0)

    def test_buildRollup(self) -> None:
        """Verify Predicted-vs-Quoted SKU sensitivity rollup and ASCII lines."""
        res = core.VarianceResolver(self._buildConfig())
        cats = [
            {
                "rfq_id": "02A_800VDC_Switchgear_and_OE",
                "baseline_pred": 500000.0,
                "has_full_quote": True,
                "full_min": 520000.0,
                "full_max": 540000.0,
                "full_mid": 530000.0,
            },
            {
                "rfq_id": "08_NVIDIA_Vera_Rubin_DSX_Pod_and_Storage",
                "baseline_pred": 4000000.0,
                "has_full_quote": False,
                "item_rollup_cnt": 1,
                "item_rollup_pred": 2000000.0,
                "item_rollup_min": 1900000.0,
                "item_rollup_max": 1900000.0,
                "item_rollup_mid": 1900000.0,
            },
        ]
        rollup = res.buildRollup(cats)
        self.assertTrue(rollup["enabled"])
        self.assertEqual(len(rollup["sku_rows"]), 2)
        lines = core.VarianceResolver.formatLines(rollup, currency="USD")
        self.assertTrue(any("alt_ac_pod" in ln for ln in lines))

    def test_loadFinance(self) -> None:
        """Verify BOM ID parsing and finance/{bom,compute_options}.json load."""
        ids = core.VarianceResolver.parse_bom_ids(
            "BOM 5.1, 5.2, 5.3 & OpEx 6"
        )
        self.assertEqual(ids, ["BOM 5.1", "BOM 5.2", "BOM 5.3", "OpEx 6"])
        self.assertEqual(
            core.VarianceResolver.parseBomIds("BOM 5.1+5.2 Opt 2B"),
            ["BOM 5.1", "BOM 5.2"],
        )
        self.assertEqual(core.VarianceResolver.parseBomIds("5.1"), ["BOM 5.1"])

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            fin_dir = paths.domainDataDir / "finance"
            fin_dir.mkdir(parents=True, exist_ok=True)
            (fin_dir / "bom.json").write_text(
                json.dumps(
                    {
                        "bom_version": "v12.0",
                        "categories": [
                            {
                                "id": "chp",
                                "title": "CHP Prime Movers",
                                "items": [
                                    {
                                        "id": "5.1",
                                        "label": "2x 2MW Gas CHP",
                                        "total_usd": 2445000,
                                        "rfq_id": "01_CHP",
                                    },
                                    {
                                        "bom_id": "BOM 5.2",
                                        "label": "2N Cold Start",
                                        "total_usd": 35000,
                                        "rfq_id": "01_CHP",
                                    },
                                ],
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            skus = [
                {
                    "sku_id": f"sku_{i:02d}_{'nvidia' if i < 8 else 'amd'}",
                    "oem": "NVIDIA" if i < 8 else "AMD",
                    "bus": "800_vdc" if i < 6 else "480_vac_50_vdc",
                    "racks": 8,
                    "gpus": 576,
                    "it_mw": 1.2,
                }
                for i in range(12)
            ]
            (fin_dir / "compute_options.json").write_text(
                json.dumps({"options": skus}), encoding="utf-8"
            )
            fin = core.VarianceResolver.load_finance(paths)
            self.assertTrue(fin["bom_exists"])
            self.assertTrue(fin["compute_options_exists"])
            self.assertEqual(fin["bom_path"], "hcip/data/finance/bom.json")
            self.assertEqual(fin["total_skus"], 12)
            self.assertTrue("BOM 5.1" in fin["bom_items_by_id"])

    def test_alignThread(self) -> None:
        """Verify per-thread BOM items, 12-SKU coverage, and >14d stale flag."""
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            paths = core.Paths(projects_root=root, domain_project="hcip")
            fin_dir = paths.domainDataDir / "finance"
            fin_dir.mkdir(parents=True, exist_ok=True)
            (fin_dir / "bom.json").write_text(
                json.dumps(
                    {
                        "categories": {
                            "power": [
                                {
                                    "bom_id": "BOM 5.1",
                                    "name": "2MW CHP",
                                    "baseline_usd": 2445000,
                                    "rfq_id": "01_CHP",
                                }
                            ]
                        }
                    }
                ),
                encoding="utf-8",
            )
            (fin_dir / "compute_options.json").write_text(
                json.dumps(
                    {
                        "picklist": [
                            {
                                "sku_id": f"sku_{i:02d}",
                                "oem": "NVIDIA" if i < 8 else "AMD",
                            }
                            for i in range(12)
                        ]
                    }
                ),
                encoding="utf-8",
            )
            fin = core.VarianceResolver.loadFinance(paths)
            now_ts = 1797422400.0
            chp_rec = {"key": "01_CHP__Crusader", "rfq_id": "01_CHP"}
            stale_q = {
                "quoted_price_usd": 3080000,
                "notes": "Confirmed Nov 23; reconfirm prior to April 15, 2027 PO.",
            }
            a_chp = core.VarianceResolver.align_thread(
                chp_rec, stale_q, finance=fin, now_ts=now_ts
            )
            self.assertEqual(a_chp["bom_item_ids"], ["BOM 5.1"])
            self.assertEqual(
                a_chp["compute_sku_coverage"]["coverage_label"], "12/12 SKUs"
            )
            self.assertEqual(a_chp["quote_date"], "2026-11-23")
            self.assertGreater(a_chp["quote_age_days"], 14)
            self.assertTrue(a_chp["quote_stale"])

            pod_rec = {
                "key": "08_Pod__NvidiaDirect",
                "rfq_id": "08_Pod",
                "vendor_name": "NVIDIA Enterprise",
            }
            fresh_q = {"quoted_price_usd": 4100000, "quote_date": "2026-12-10"}
            a_pod = core.VarianceResolver.alignThread(
                pod_rec, fresh_q, finance=fin, now_ts=now_ts
            )
            self.assertEqual(
                a_pod["compute_sku_coverage"]["covered_count"], 8
            )
            self.assertFalse(a_pod["quote_stale"])

            summary = core.VarianceResolver.format_finance_summary(
                fin, [a_chp, a_pod]
            )
            self.assertEqual(summary["total_compute_skus"], 12)
            self.assertEqual(summary["stale_quotes_count"], 1)


if __name__ == "__main__":
    unittest.main()
