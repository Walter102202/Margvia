# Firestore native database + composite indexes (PRD section 20).
#
# Single-field indexes are automatic; composites below cover:
#   1. every index the PRD section 20 "Required indexes" list demands, and
#   2. every equality-filter + order_by query the services actually issue
#      through the DocumentStore port (an equality+order_by query requires a
#      composite in Firestore; equality-only queries do not).

resource "google_firestore_database" "margvia" {
  project     = var.project_id
  name        = "(default)"
  location_id = var.firestore_location_id
  type        = "FIRESTORE_NATIVE"

  # Demo project: allow terraform destroy to tear the database down.
  delete_protection_state = "DELETE_PROTECTION_DISABLED"
  deletion_policy         = "DELETE"

  depends_on = [google_project_service.required]
}

locals {
  # name => { collection, fields = [[field_path, order], ...] }
  firestore_composite_indexes = {
    # ---- Found by auditing every order_by call site on GCP day ------------
    # These two queries work in local mode and only Firestore enforces the
    # index, so nothing local can catch them: the store just answers.
    #
    # commerce_api GET /v1/detector-runs (routes/detector_runs.py:25): one
    # equality plus order_by on a different field needs its own composite --
    # the 3-field detector_runs index below cannot serve it, because Firestore
    # will not skip detector_name in the middle. Without this the Console
    # dashboard 500s on load and on every tick.
    detector_runs_store_evaluated = {
      collection = "detector_runs"
      fields     = [["store_id", "ASCENDING"], ["evaluated_at", "DESCENDING"]]
    }
    # commerce_api Scenario Lab sandbox palette (sandbox_service.py:340).
    # The campaigns collection had no composite index at all.
    campaigns_store_status_campaign = {
      collection = "campaigns"
      fields     = [["store_id", "ASCENDING"], ["status", "ASCENDING"], ["campaign_id", "ASCENDING"]]
    }
    # ---- PRD section 20 "Required indexes" -------------------------------
    # Open incidents by store_id + status + priority.
    incidents_store_status_priority = {
      collection = "incidents"
      fields     = [["store_id", "ASCENDING"], ["status", "ASCENDING"], ["priority", "ASCENDING"]]
    }
    # Signals by store_id + type + detected_at.
    signals_store_type_detected = {
      collection = "signals"
      fields     = [["store_id", "ASCENDING"], ["type", "ASCENDING"], ["detected_at", "DESCENDING"]]
    }
    # Actions by incident_id + created_at.
    actions_incident_created = {
      collection = "actions"
      fields     = [["incident_id", "ASCENDING"], ["created_at", "ASCENDING"]]
    }
    # Events by store_id + event_type + occurred_at.
    events_store_type_occurred = {
      collection = "events"
      fields     = [["store_id", "ASCENDING"], ["event_type", "ASCENDING"], ["occurred_at", "DESCENDING"]]
    }
    # commerce_api GET /v1/shopify/activity (shopify_activity_service.py): the
    # Lab polls this while it is open, so the newest Shopify events are read in
    # the store rather than by sorting the collection in Python. The index above
    # cannot serve it -- Firestore will not skip event_type in the middle.
    events_store_source_occurred = {
      collection = "events"
      fields     = [["store_id", "ASCENDING"], ["source", "ASCENDING"], ["occurred_at", "DESCENDING"]]
    }
    # Sessions/orders by occurred_at for rolling windows (store-scoped).
    sessions_store_occurred = {
      collection = "sessions"
      fields     = [["store_id", "ASCENDING"], ["occurred_at", "DESCENDING"]]
    }
    orders_store_occurred = {
      collection = "orders"
      fields     = [["store_id", "ASCENDING"], ["occurred_at", "DESCENDING"]]
    }
    # Detector runs by store_id + detector_name + evaluated_at.
    detector_runs_store_name_evaluated = {
      collection = "detector_runs"
      fields     = [["store_id", "ASCENDING"], ["detector_name", "ASCENDING"], ["evaluated_at", "DESCENDING"]]
    }
    # Model calls by workflow_run_id + started_at.
    model_calls_run_started = {
      collection = "model_calls"
      fields     = [["workflow_run_id", "ASCENDING"], ["started_at", "ASCENDING"]]
    }
    # Agent runs by goal_id + started_at.
    agent_runs_goal_started = {
      collection = "agent_runs"
      fields     = [["goal_id", "ASCENDING"], ["started_at", "ASCENDING"]]
    }

    # ---- Composites the shipped query shapes require ----------------------
    # commerce_api GET /v1/incidents (with and without status filter,
    # ordered by opened_at descending).
    incidents_store_opened = {
      collection = "incidents"
      fields     = [["store_id", "ASCENDING"], ["opened_at", "DESCENDING"]]
    }
    incidents_store_status_opened = {
      collection = "incidents"
      fields     = [["store_id", "ASCENDING"], ["status", "ASCENDING"], ["opened_at", "DESCENDING"]]
    }
    # commerce_api goal_service: latest active/paused goal per store.
    goals_store_status_updated = {
      collection = "goals"
      fields     = [["store_id", "ASCENDING"], ["status", "ASCENDING"], ["_updated_at", "DESCENDING"]]
    }
    # commerce_api storefront view (stable product/bundle ordering).
    products_store_product = {
      collection = "products"
      fields     = [["store_id", "ASCENDING"], ["product_id", "ASCENDING"]]
    }
    bundles_store_bundle = {
      collection = "bundles"
      fields     = [["store_id", "ASCENDING"], ["bundle_id", "ASCENDING"]]
    }
    # commerce_api cost roll-up (GET /v1/goals/{id}/costs, PRD 24.7).
    model_calls_goal_started = {
      collection = "model_calls"
      fields     = [["goal_id", "ASCENDING"], ["started_at", "ASCENDING"]]
    }
    # commerce_api incident trace assembly (GET /v1/incidents/{id}/trace).
    model_calls_incident_started = {
      collection = "model_calls"
      fields     = [["incident_id", "ASCENDING"], ["started_at", "ASCENDING"]]
    }
    agent_runs_incident_started = {
      collection = "agent_runs"
      fields     = [["incident_id", "ASCENDING"], ["started_at", "ASCENDING"]]
    }
    actions_incident_started = {
      collection = "actions"
      fields     = [["incident_id", "ASCENDING"], ["started_at", "ASCENDING"]]
    }
    # Merchant-intervention design extension: incident thread and goal history.
    merchant_instructions_store_incident_created = {
      collection = "merchant_instructions"
      fields     = [["store_id", "ASCENDING"], ["incident_id", "ASCENDING"], ["created_at", "ASCENDING"]]
    }
    goal_amendments_store_goal_created = {
      collection = "goal_amendments"
      fields     = [["store_id", "ASCENDING"], ["goal_id", "ASCENDING"], ["created_at", "ASCENDING"]]
    }
    # commerce_api Scenario Lab: latest run per scenario.
    scenario_runs_scenario_virtual_start = {
      collection = "scenario_runs"
      fields     = [["scenario_id", "ASCENDING"], ["virtual_start", "DESCENDING"]]
    }
    # margvia_domain.business_clock.latest_scenario_run: latest run per store
    # (every business_now() stamp and the goal summary's partial flag).
    scenario_runs_store_virtual_start = {
      collection = "scenario_runs"
      fields     = [["store_id", "ASCENDING"], ["virtual_start", "DESCENDING"]]
    }
    # commerce_api goal summary (GET /v1/goals/{id}/summary, PRD 9.6): the
    # closing snapshot (store_id + as_of <= horizon end, newest first) and the
    # raw-event count inside the horizon (store_id + occurred_at range).
    business_snapshots_store_as_of = {
      collection = "business_snapshots"
      fields     = [["store_id", "ASCENDING"], ["as_of", "DESCENDING"]]
    }
    events_store_occurred = {
      collection = "events"
      fields     = [["store_id", "ASCENDING"], ["occurred_at", "ASCENDING"]]
    }
  }
}

resource "google_firestore_index" "composite" {
  for_each = local.firestore_composite_indexes

  project     = var.project_id
  database    = google_firestore_database.margvia.name
  collection  = each.value.collection
  query_scope = "COLLECTION"

  dynamic "fields" {
    for_each = each.value.fields
    content {
      field_path = fields.value[0]
      order      = fields.value[1]
    }
  }
}
