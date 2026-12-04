"""The transactions view is read by every page, so it has to stay quick as payments pile up. Its per-transaction
lookups are set-based now (transaction_current and the pending-proposal id are read once, not searched for each
row), and these tests hold that: the plan has no per-row subquery, a realistic read is fast, and the pending
proposal id still picks the same proposal as the old per-row search did."""
import json
import time

from tests.server_helpers import add_context, add_label, add_request, add_transaction, seed_taxonomy, transaction


def _propose(con, proposal_id, txn_ids):
    con.execute("INSERT INTO category_proposals (id, options, txn_ids, proposed_at) "
                "VALUES (%s, '[]'::jsonb, %s, '2026-10-01')", [proposal_id, json.dumps(txn_ids)])


class TestPendingProposal:
    def test_a_transaction_shows_the_earliest_proposal_that_holds_it(self, pg):
        add_transaction(pg, "tx_1")
        add_transaction(pg, "tx_2")
        _propose(pg, 7, ["tx_1", "tx_2"])
        _propose(pg, 3, ["tx_1"])
        assert transaction(pg, "tx_1")["pending_category_proposal_id"] == 3
        assert transaction(pg, "tx_2")["pending_category_proposal_id"] == 7

    def test_a_held_transaction_id_only_matches_as_text(self, pg):
        """A number in the list is not the text id it looks like, as with the old `txn_ids ? id` search."""
        add_transaction(pg, "5")
        add_transaction(pg, "tx_9")
        _propose(pg, 1, [5, "tx_9"])
        assert transaction(pg, "5")["pending_category_proposal_id"] is None
        assert transaction(pg, "tx_9")["pending_category_proposal_id"] == 1

    def test_a_transaction_no_proposal_holds_has_none(self, pg):
        add_transaction(pg, "tx_1")
        _propose(pg, 1, ["tx_2"])
        assert transaction(pg, "tx_1")["pending_category_proposal_id"] is None


class TestReadingTheView:
    def test_the_plan_has_no_per_row_subquery(self, pg):
        plan = "\n".join(r[0] for r in pg.execute("EXPLAIN (COSTS OFF) SELECT * FROM transactions").fetchall())
        assert "SubPlan" not in plan

    def test_the_context_lookup_runs_once_not_once_per_transaction(self, pg):
        """Every node that reads context_events runs once for the whole view, not once per transaction."""
        for n in range(300):
            txn_id = f"tx_{n:04d}"
            add_transaction(pg, txn_id, received_at="2026-10-01 12:00:01")
            add_context(pg, txn_id, context="lunch")
            if n % 4 == 0:
                add_request(pg, txn_id)
        plan = pg.execute("EXPLAIN (ANALYZE, FORMAT JSON) SELECT * FROM transactions").fetchone()[0][0]["Plan"]

        def nodes_on_context_events(node):
            if node.get("Relation Name") == "context_events" or node.get("Index Name") == "context_events_by_txn":
                yield node
            for child in node.get("Plans", []):
                yield from nodes_on_context_events(child)

        loops = [node["Actual Loops"] for node in nodes_on_context_events(plan)]
        assert loops, "the plan should read context_events"
        assert max(loops) == 1, f"context_events is read {max(loops)} times, once per transaction"

    def test_the_roles_view_reads_a_thousand_transactions_quickly(self, pg):
        seed_taxonomy(pg)
        for n in range(1000):
            txn_id = f"tx_{n:04d}"
            add_transaction(pg, txn_id, received_at="2026-10-01 12:00:01", amount=-100 - n)
            if n % 3 == 0:
                pg.execute("INSERT INTO transaction_updates (txn_id, payload, source) VALUES (%s, %s, 'webhook')",
                           [txn_id, json.dumps({"type": "transaction.updated",
                                                "data": {"settled": "2026-10-02T03:00:00Z"}})])
            add_context(pg, txn_id, context="lunch")
            if n % 2 == 0:
                add_label(pg, txn_id, subcategory_id=1)
        _propose(pg, 1, [f"tx_{n:04d}" for n in range(0, 1000, 10)])

        query = "SELECT * FROM transaction_roles"
        pg.execute(query).fetchall()  # warm up
        start = time.perf_counter()
        rows = pg.execute(query).fetchall()
        elapsed_ms = (time.perf_counter() - start) * 1000
        assert len(rows) == 1000
        assert elapsed_ms < 300, f"transaction_roles took {elapsed_ms:.0f} ms for 1000 transactions"
