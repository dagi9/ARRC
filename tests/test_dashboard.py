"""Tests for Dashboard (Milestone 8).

Verifies:
- Dashboard server starts and serves HTML
- API endpoints return correct data
- Dashboard connects to actual backend services
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import threading
import time
import urllib.request

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from arrc.dashboard.server import DashboardServer
from arrc.core.orchestrator import Orchestrator
from arrc.persistence.database import Database, init_db


def _http_get(path: str, port: int = 18080) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}")
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def test_dashboard_starts_and_serves():
    """Dashboard server starts and serves HTML."""
    tmp_db = "/tmp/test_dashboard_arrc.db"
    if os.path.exists(tmp_db):
        os.unlink(tmp_db)

    db = Database(tmp_db)
    db.connect()
    db.migrate()

    orch = Orchestrator(db=db)
    dashboard = DashboardServer(host="127.0.0.1", port=18080, orchestrator=orch)
    dashboard.start()
    time.sleep(0.5)

    try:
        # Test HTML page
        req = urllib.request.Request("http://127.0.0.1:18080/")
        with urllib.request.urlopen(req, timeout=5) as resp:
            html_content = resp.read().decode("utf-8")
            assert "ARRC 2.0" in html_content
            assert "Dashboard" in html_content

        # Test API overview
        data = _http_get("/api/overview")
        assert "active_agents" in data
        assert "max_agents" in data
        assert data["max_agents"] == 7

        # Test CSS and JS
        req = urllib.request.Request("http://127.0.0.1:18080/style.css")
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200

        req = urllib.request.Request("http://127.0.0.1:18080/app.js")
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert resp.status == 200

        print("PASS: test_dashboard_starts_and_serves")
    finally:
        dashboard.stop()
        db.close()
        if os.path.exists(tmp_db):
            os.unlink(tmp_db)


def test_dashboard_agent_endpoints():
    """Dashboard agent API reflects orchestrator state."""
    tmp_db = "/tmp/test_dashboard_agents.db"
    if os.path.exists(tmp_db):
        os.unlink(tmp_db)

    db = Database(tmp_db)
    db.connect()
    db.migrate()

    orch = Orchestrator(db=db)
    dashboard = DashboardServer(host="127.0.0.1", port=18081, orchestrator=orch)
    dashboard.start()
    time.sleep(0.5)

    try:
        # Initially no agents
        data = _http_get("/api/agents", port=18081)
        assert isinstance(data, list)

        # Spawn an agent via dashboard API
        req = urllib.request.Request(
            "http://127.0.0.1:18081/api/agents/spawn",
            data=json.dumps({"agent_id": "test-agent-1", "role": "backend_builder", "model": "nim/llama-3.1-8b-instruct"}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            result = json.loads(resp.read().decode("utf-8"))
            assert result.get("success") is True

        # Verify agent appears in list
        data = _http_get("/api/agents", port=18081)
        agent_ids = [a["agent_id"] for a in data]
        assert "test-agent-1" in agent_ids

        print("PASS: test_dashboard_agent_endpoints")
    finally:
        dashboard.stop()
        db.close()
        if os.path.exists(tmp_db):
            os.unlink(tmp_db)


def test_dashboard_pse_endpoints():
    """Dashboard PSE API reflects PSE server state."""
    from arrc.mcp.pse_server import PSEServer

    tmp_db = "/tmp/test_dashboard_pse.db"
    if os.path.exists(tmp_db):
        os.unlink(tmp_db)

    db = Database(tmp_db)
    db.connect()
    db.migrate()

    pse = PSEServer(db=db)
    dashboard = DashboardServer(host="127.0.0.1", port=18082, pse_server=pse)
    dashboard.start()
    time.sleep(0.5)

    try:
        # Create a problem and proposal via PSE directly
        import asyncio

        async def setup():
            problem = await pse.report_problem(
                description="Test dashboard PSE problem",
                evidence={"test": True},
                severity="medium",
            )
            proposal = await pse.investigate_and_propose(problem.problem_id)
            await pse.evaluate_proposal(proposal.proposal_id)
            return proposal.proposal_id

        proposal_id = asyncio.new_event_loop().run_until_complete(setup())

        # Verify PSE API returns the proposal
        data = _http_get("/api/pse", port=18082)
        proposals = data.get("proposals", [])
        assert len(proposals) >= 1
        proposal_ids = [p["proposal_id"] for p in proposals]
        assert proposal_id in proposal_ids

        print("PASS: test_dashboard_pse_endpoints")
    finally:
        dashboard.stop()
        db.close()
        if os.path.exists(tmp_db):
            os.unlink(tmp_db)


if __name__ == "__main__":
    print("Running Dashboard tests (Milestone 8)...")
    test_dashboard_starts_and_serves()
    test_dashboard_agent_endpoints()
    test_dashboard_pse_endpoints()
    print("All Milestone 8 tests passed.")
