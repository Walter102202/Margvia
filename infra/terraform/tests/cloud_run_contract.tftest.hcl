mock_provider "google" {
  mock_data "google_project" {
    defaults = {
      number = "308392207203"
    }
  }
}

mock_provider "google-beta" {}

run "safe_defaults" {
  command = plan

  variables {
    project_id = "margvia-test"
    image_tag  = "test-sha"
  }

  assert {
    condition     = google_cloud_run_v2_service.commerce_api.template[0].timeout == "900s"
    error_message = "commerce_api needs enough time for the in-region Scenario Lab seed."
  }

  assert {
    condition     = google_cloud_run_v2_service.commerce_api.template[0].containers[0].resources[0].limits["memory"] == "1Gi"
    error_message = "commerce_api needs 1Gi while seeding and serving the public demo API."
  }

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.commerce_api.template[0].containers[0].env : env.value
      if env.name == "MARGVIA_SHOPIFY_ENABLED"
    ]) == "false"
    error_message = "Shopify must remain disabled unless the deploy explicitly opts in."
  }

  assert {
    condition = alltrue([
      for service in [
        google_cloud_run_v2_service.commerce_api,
        google_cloud_run_v2_service.signal_worker,
        google_cloud_run_v2_service.agent_runtime,
        ] : one([
          for env in service.template[0].containers[0].env : env.value
          if env.name == "MARGVIA_SHOPIFY_AUTHORITATIVE"
      ]) == "false"
    ])
    error_message = "All Python services must share the disabled Shopify authority default."
  }

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.agent_runtime.template[0].containers[0].env : env.value
      if env.name == "MARGVIA_AGENT_ORCHESTRATOR"
    ]) == "workflow"
    error_message = "The submission Agent Runtime must execute the native ADK workflow."
  }

  assert {
    condition = length([
      for env in google_cloud_run_v2_service.commerce_api.template[0].containers[0].env : env
      if contains([
        "MARGVIA_SHOPIFY_SHOP_DOMAIN",
        "MARGVIA_SHOPIFY_ADMIN_TOKEN",
        "MARGVIA_SHOPIFY_WEBHOOK_SECRET",
        "MARGVIA_SHOPIFY_LOCATION_ID",
      ], env.name)
    ]) == 0
    error_message = "A default plan must not resolve or mount Shopify connection secrets."
  }
}

run "public_shopify_deploy" {
  command = plan

  override_resource {
    target          = google_service_account.commerce_api
    override_during = plan
    values = {
      email = "margvia-commerce-api@margvia-test.iam.gserviceaccount.com"
      name  = "projects/margvia-test/serviceAccounts/margvia-commerce-api@margvia-test.iam.gserviceaccount.com"
    }
  }

  override_resource {
    target          = google_service_account.signal_worker
    override_during = plan
    values = {
      email = "margvia-signal-worker@margvia-test.iam.gserviceaccount.com"
      name  = "projects/margvia-test/serviceAccounts/margvia-signal-worker@margvia-test.iam.gserviceaccount.com"
    }
  }

  override_resource {
    target          = google_service_account.agent_runtime
    override_during = plan
    values = {
      email = "margvia-agent-runtime@margvia-test.iam.gserviceaccount.com"
      name  = "projects/margvia-test/serviceAccounts/margvia-agent-runtime@margvia-test.iam.gserviceaccount.com"
    }
  }

  override_resource {
    target          = google_service_account.scheduler
    override_during = plan
    values = {
      email = "margvia-scheduler@margvia-test.iam.gserviceaccount.com"
      name  = "projects/margvia-test/serviceAccounts/margvia-scheduler@margvia-test.iam.gserviceaccount.com"
    }
  }

  override_resource {
    target          = google_cloud_run_v2_service.web
    override_during = plan
    values = {
      uri = "https://margvia-web-hash-uc.a.run.app"
    }
  }

  override_resource {
    target          = google_project_service_identity.cloud_tasks
    override_during = plan
    values = {
      email = "service-308392207203@gcp-sa-cloudtasks.iam.gserviceaccount.com"
    }
  }

  variables {
    project_id      = "margvia-test"
    image_tag       = "test-sha"
    shopify_enabled = true
    runtime_secret_versions = {
      internal_token         = "11"
      operator_token         = "12"
      shopify_shop_domain    = "13"
      shopify_admin_token    = "14"
      shopify_webhook_secret = "15"
      shopify_location_id    = "16"
    }
  }

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.commerce_api.template[0].containers[0].env : env.value
      if env.name == "MARGVIA_SHOPIFY_ENABLED"
    ]) == "true"
    error_message = "The opted-in deploy must enable Shopify on commerce_api."
  }


  assert {
    condition = alltrue([
      for service in [
        google_cloud_run_v2_service.commerce_api,
        google_cloud_run_v2_service.signal_worker,
        google_cloud_run_v2_service.agent_runtime,
        ] : one([
          for env in service.template[0].containers[0].env : env.value
          if env.name == "MARGVIA_SHOPIFY_AUTHORITATIVE"
      ]) == "true"
    ])
    error_message = "Every Python service must treat Shopify as authoritative when opted in."
  }

  assert {
    condition = one([
      for env in google_cloud_run_v2_service.commerce_api.template[0].containers[0].env : env.value
      if env.name == "MARGVIA_SCHEDULER_SERVICE_ACCOUNT_EMAIL"
    ]) == google_service_account.scheduler.email
    error_message = "commerce_api must verify Scheduler OIDC against its exact service account."
  }

  assert {
    condition = alltrue(flatten([
      for service in [
        google_cloud_run_v2_service.signal_worker,
        google_cloud_run_v2_service.agent_runtime,
        ] : [
        for env in service.template[0].containers[0].env :
        env.name != "MARGVIA_SCHEDULER_SERVICE_ACCOUNT_EMAIL"
      ]
    ]))
    error_message = "Only commerce_api needs the Scheduler verifier identity."
  }

  assert {
    condition = alltrue([
      for service in [
        google_cloud_run_v2_service.commerce_api,
        google_cloud_run_v2_service.signal_worker,
        google_cloud_run_v2_service.agent_runtime,
        ] : one([
          for env in service.template[0].containers[0].env : env.value_source[0].secret_key_ref[0].version
          if env.name == "MARGVIA_INTERNAL_TOKEN"
      ]) == "11"
    ])
    error_message = "Every Python service must mount the independently pinned internal token."
  }

  assert {
    condition = alltrue([
      for name, version in {
        MARGVIA_OPERATOR_TOKEN         = "12"
        MARGVIA_SHOPIFY_SHOP_DOMAIN    = "13"
        MARGVIA_SHOPIFY_ADMIN_TOKEN    = "14"
        MARGVIA_SHOPIFY_WEBHOOK_SECRET = "15"
        MARGVIA_SHOPIFY_LOCATION_ID    = "16"
        } : one([
          for env in google_cloud_run_v2_service.commerce_api.template[0].containers[0].env : env.value_source[0].secret_key_ref[0].version
          if env.name == name
      ]) == version
    ])
    error_message = "Commerce must mount each operator/Shopify secret at its own pinned version."
  }

  assert {
    condition = alltrue(flatten([
      for service in [
        google_cloud_run_v2_service.signal_worker,
        google_cloud_run_v2_service.agent_runtime,
        ] : [
        for env in service.template[0].containers[0].env :
        !contains([
          "MARGVIA_SHOPIFY_ENABLED",
          "MARGVIA_SHOPIFY_SHOP_DOMAIN",
          "MARGVIA_SHOPIFY_ADMIN_TOKEN",
          "MARGVIA_SHOPIFY_WEBHOOK_SECRET",
          "MARGVIA_SHOPIFY_LOCATION_ID",
          "MARGVIA_OPERATOR_TOKEN",
        ], env.name)
      ]
    ]))
    error_message = "Shopify and operator credentials belong only on commerce_api."
  }

  assert {
    condition = (
      length(google_secret_manager_secret_iam_member.shopify_secret_accessors) == 4 &&
      alltrue([
        for grant in google_secret_manager_secret_iam_member.shopify_secret_accessors :
        grant.member == "serviceAccount:${google_service_account.commerce_api.email}"
      ]) &&
      google_secret_manager_secret_iam_member.operator_token_accessor.member == "serviceAccount:${google_service_account.commerce_api.email}"
    )
    error_message = "Only the commerce_api service account may access Shopify/operator secrets."
  }

  assert {
    condition = (
      google_cloud_run_v2_service_iam_member.commerce_api_public.member == "allUsers" &&
      google_cloud_run_v2_service_iam_member.web_public.member == "allUsers"
    )
    error_message = "The judged web UI and its authenticated API must remain public."
  }

  assert {
    condition = toset(split(",", one([
      for env in google_cloud_run_v2_service.commerce_api.template[0].containers[0].env : env.value
      if env.name == "MARGVIA_CORS_ORIGINS"
      ]))) == toset([
      "https://margvia-web-308392207203.us-central1.run.app",
      "https://margvia-web-hash-uc.a.run.app",
    ])
    error_message = "Both Cloud Run URL aliases must be allowed to load the public API."
  }

  assert {
    condition     = output.web_url == "https://margvia-web-308392207203.us-central1.run.app"
    error_message = "The hosted-project output must use the canonical URL that is baked into CORS."
  }

  assert {
    condition = (
      google_service_account_iam_member.cloud_tasks_acts_as_agent_for_tasks.role == "roles/iam.serviceAccountUser" &&
      google_service_account_iam_member.cloud_tasks_acts_as_agent_for_tasks.member == "serviceAccount:service-308392207203@gcp-sa-cloudtasks.iam.gserviceaccount.com"
    )
    error_message = "The Cloud Tasks service agent must be allowed to mint Agent Runtime OIDC tokens."
  }
}
