Feature: FEAT-000 Application Foundation

  @FEAT-000 @FAC-001
  Scenario: Open the workspace in a local preview
    Given the local workspace preview and API are running without business data
    When a visitor opens the workspace home page
    Then they see Overview, workspace navigation, and a notice that this is a preview
    And they see that business records are not loaded and business currency is not configured

  @FEAT-000 @FAC-001
  Scenario: Check API liveness without exposing internal details
    Given the local API is running without a database connection
    When a visitor requests API health without signing in
    Then the API returns HTTP 200 with only the liveness status "ok"
    And the response reveals no credentials, configuration, or database state

  @FEAT-000 @FAC-001
  Scenario: Open the production workspace and API on one origin
    Given the API is serving the built workspace without a separate frontend preview server
    When a visitor opens the workspace home page on the API origin
    Then the workspace shell and its built assets load from that origin
    And a direct visit to an unknown workspace page shows the workspace's page-not-found view
    And a missing asset or unknown API route returns HTTP 404 instead of the workspace page
    When the visitor checks the API connection from Overview
    Then the request stays on the same origin and Overview reports that the API is reachable

  @FEAT-000 @FAC-002
  Scenario: Navigate the desktop workspace without a mouse
    Given a keyboard user opens Overview in a wide browser window
    When they tab into the workspace
    Then the skip link shows visible focus and moves focus to the main content when activated
    When they use the keyboard to reach the workspace navigation and theme control
    Then navigation appears in a side rail and identifies Overview as the current page
    And the navigation link and theme control show visible focus and can be activated with the keyboard

  @FEAT-000 @FAC-002
  Scenario: Use compact navigation without losing keyboard access
    Given a keyboard user opens Overview in a narrow browser window
    When they move through the workspace controls with Tab and Shift+Tab
    Then workspace navigation sits above the content instead of in a side rail
    And the skip link, Overview link, and theme control remain reachable with visible focus
    And they can activate the Overview link with the keyboard

  @FEAT-000 @FAC-002
  Scenario: Identify and correct a field on a consuming screen
    Given a controlled preview of a screen using a shared field with a label and a hint
    When the visitor focuses the field and submits an invalid value
    Then the field has the same visible and accessible name
    And assistive technology can identify the field as invalid and read its hint and error

  @FEAT-000 @FAC-002
  Scenario: Cancel a confirmation and return to the task
    Given a controlled preview of a screen with a shared confirmation dialog and a fallback focus target
    When the visitor opens the dialog with the keyboard
    Then assistive technology can identify its title and description and focus starts on Cancel
    And Tab and Shift+Tab cycle between the dialog actions without entering the background page
    When the visitor presses Escape
    Then the dialog closes without confirming and focus returns to the opening control
    When they reopen the dialog and close it after the opening control has been removed
    Then focus moves to the screen's fallback target

  @FEAT-000 @FAC-002
  Scenario: Hear connection progress and the outcome of a retry
    Given the local preview can hold a health response until the visitor observes the pending state
    When the visitor starts the connection check using the keyboard
    Then the preview shows and announces that the connection is being checked while the response is pending
    And the visitor cannot start a duplicate check while waiting
    When the preview receives a failure response
    Then the visitor sees and hears that the API could not be reached and is offered a retry
    When they retry and the API responds successfully
    Then the preview shows and announces that the API is reachable without moving keyboard focus

  @FEAT-000 @FAC-003
  Scenario: Review release evidence for the exact candidate
    Given a candidate artifact and an approved release toolchain and business-logic scope
    When the release reviewer assesses evidence for that candidate
    Then the evidence includes a successful build, lint run, and required tests
    And line coverage is at least 80 percent across the approved backend business-logic files
    And the dependency scan and software bill of materials cover the candidate's resolved dependencies
    And promotion is blocked by missing evidence, an untriaged finding, or an unresolved high or critical finding

  @FEAT-000 @FAC-003
  Scenario: Roll back the staging application without losing acknowledged data
    Given isolated staging with synthetic records, a pinned prior application, and a backward-compatible migration
    When the candidate runs on the migrated database and acknowledges a write
    And the operator redeploys the pinned prior application without restoring or downgrading the database
    Then the prior application is healthy, serves the workspace, and can read and write on the migrated schema
    And both the pre-existing data and the candidate's acknowledged write are intact
    And the operator records both artifact digests and the verification results

  @FEAT-000 @FAC-003
  Scenario: Recover the database and verify the restored workspace
    Given an approved recovery drill in isolated staging with no production traffic or outbound email
    And a timed ledger of synthetic commits that includes records due for deletion and records on hold
    When the operator records service loss and restores to the selected point before failure in a separate database
    Then the source database remains untouched and the restored commits match the ledger through that point
    And the newest verified recoverable commit is no more than one hour before the failure point
    When the operator applies the approved retention, deletion, and hold rules before reopening access
    Then expired records are not re-exposed in the workspace, audit history, reports, or exports
    And held records remain preserved with only authorized access
    And the owner can invite staff, who can sign in after accepting but cannot manage access or sign in after revocation
    And categorized spending updates monthly budget usage and warning and limit alerts are not duplicated
    And corrected transactions remain auditable and monthly figures reconcile between the report and its CSV
    And the recovered application is healthy and verified no more than four hours after service loss
    And the operator records the measured recovery point, recovery time, and verification evidence

  @FEAT-000 @FAC-003
  Scenario: Review user-visible timing under approved workload conditions
    Given the launch and growth workloads and their response-time limits are approved for isolated staging
    When finance staff save a transaction, open the dashboard, run a monthly report, and export its CSV
    Then the measured end-to-end 95th percentile times meet the approved limits under each workload
    And concurrent entry and reporting yield no lost saves or inconsistent totals
    And the owner and finance staff reconcile the report and CSV and record elapsed time against the agreed manual baseline

  @FEAT-000 @FAC-003
  Scenario: Leave unresolved release gates pending
    Given a required staging capability, domain workflow, data rule, or workload has not been approved or is unavailable
    When the release reviewer assesses the affected gate
    Then the gate remains pending and does not count toward release sign-off
    And a local smoke check or synthetic timeline is not accepted as proof of staging rollback or recovery
