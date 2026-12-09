Feature: FEAT-003 Dashboard and Monthly Reporting
  The owner and finance staff can prepare the same monthly report from the shared ledger.

  @FEAT-003 @FAC-001
  Scenario: A populated month reconciles across dashboard and report
    Given February 2024 has two receipts, four active expenses, a previously deleted taxi expense, and whole-business and Travel limits
    And the ledger also contains a January expense and a March receipt
    When the owner reviews February 2024 on the dashboard and monthly report
    Then both views show February 2024 in USD with 300.00 income and 100.00 expenses
    And both show Travel at 60.00, Supplies at 10.00 and the formula-like category at 30.00
    And the dashboard weekly bars show these amounts in USD:
      | Days  | Income | Expenses |
      | 1–7   | 200.10 | 39.99    |
      | 8–14  | 0.00   | 20.01    |
      | 15–21 | 99.90  | 0.00     |
      | 22–28 | 0.00   | 10.00    |
      | 29    | 0.00   | 30.00    |
    And dashboard budget usage shows 100.00 of 125.00 for the whole business and 60.00 of 75.00 for Travel, both at 80 percent

  @FEAT-003 @FAC-001
  Scenario: Switching months distinguishes income from no activity
    Given the finance staff member has just reviewed the populated February dashboard and report
    And March 2024 has only a 55.55 receipt while April 2024 has no entries and a 50.00 whole-business limit
    When the finance staff member selects March in both views
    Then both views show USD 55.55 income, USD 0.00 expenses and no category spending
    And the March weekly figures show only that receipt in days 1 through 7
    When the finance staff member switches back to February and then selects April in both views
    Then both views show exactly USD 0.00 for income and expenses and explain there is no activity or spending
    And every April weekly amount is zero with no nonzero bars or leftover category amounts
    And the only budget shown is April's whole-business limit with USD 0.00 used out of USD 50.00

  @FEAT-003 @FAC-002 @current_csv_contract_smoke
  Scenario: Both roles smoke-check the current export after a correction and a deletion
    Given the owner and finance staff member are signed in separately and have reviewed the original February 2024 figures
    When the owner corrects the February rail fare from 39.99 in Travel to 29.99 in Supplies
    Then both roles' first fresh February reports after confirmation show USD 300.00 income and USD 90.00 expenses
    And Travel shows 20.01, Supplies 39.99 and the formula-like category 30.00
    When both roles download the February CSV without further changes to the month
    Then each completed file opens in a spreadsheet with the same February 2024 period, USD currency and figures as the report
    And the formula-like category appears as literal text in one cell, not as a formula or extra columns
    When the finance staff member deletes the separate 10.00 February paper expense
    Then both roles' first fresh February reports after confirmation show USD 300.00 income and USD 80.00 expenses
    And Travel shows 20.01, Supplies 29.99 and the formula-like category 30.00
    When both roles export February again without further changes
    Then both complete spreadsheets reconcile to the revised February report in USD, with the deleted expense excluded and the formula-like label still treated as text

  @FEAT-003 @FAC-002 @approved_final_csv_contract
  Scenario: Both roles verify the revised February exports against the approved CSV contract
    Given the final CSV contract is approved for monthly export acceptance
    And the owner and finance staff member are signed in separately with the original February 2024 ledger
    When the owner corrects the rail fare to 29.99 in Supplies and both roles review and export February before any further change
    Then both complete downloads meet the approved CSV contract and reconcile to February 2024 in USD with 300.00 income and 90.00 expenses
    And the category figures match the report and the formula-like label opens as literal text in one spreadsheet cell
    When the finance staff member deletes the separate 10.00 paper expense and both roles review and export February before any further change
    Then both complete downloads meet the approved CSV contract and reconcile to February 2024 in USD with 300.00 income and 80.00 expenses
    And the category figures match the revised report, exclude the deleted expense, and preserve the formula-like label as literal text

  @FEAT-003 @FAC-002
  Scenario: A signed-out or revoked session cannot download a monthly report
    Given the February 2024 report was available to the active finance staff member
    When a signed-out visitor requests the February export directly
    Then sign-in is required and no CSV or report figures are returned
    When the owner revokes the finance staff member's access and that member requests the export with the previous session
    Then sign-in is required and no CSV or report figures are returned

  @FEAT-003 @FAC-003 @approved_workload_profiles
  Scenario: Launch and growth trials meet timing targets and preserve reconciled results
    Given approved launch and growth profiles are available for representative hosted staging with private managed MySQL
    And the trial has a known ledger, transaction edits and budget thresholds to reconcile against committed activity
    When both approved workload mixes are run and each timed browser journey is recorded
    Then in each profile the 95th percentile is at most 1 second from submitting a transaction to visible save confirmation
    And it is at most 2 seconds each from navigation or month selection to a usable dashboard and to a usable monthly report
    And it is at most 5 seconds from requesting a CSV to receiving the complete file, which must parse successfully
    And the evidence separates successful samples, expected conflicts, timeouts and unexpected outcomes for each workflow
    When overlapping growth writes, reporting reads and controlled rollback are reconciled against a known committed ledger state
    Then every acknowledged save is present, with no unexpected failures and no partial effects from rejected or rolled-back writes
    And the dashboard, budget usage, report and parsed CSV match the independent source tally for the same committed state
    And both roles' alert lists match the expected keys from committed activity, with no repeat alert for the same month, budget scope and threshold
    When both roles open a separate growth checkpoint ledger with only an April Supplies expense of USD 35.00 and a USD 50.00 whole-business limit
    Then both roles see USD 0.00 income, USD 35.00 expenses and Supplies spending, 70 percent budget usage, and no alerts
    When the owner corrects the April Supplies expense to USD 40.00
    Then both roles see USD 40.00 expenses and Supplies spending, 80 percent budget usage, and exactly one April whole-business 80 percent alert
    When the finance staff member corrects the expense back to USD 35.00
    Then both roles see USD 35.00 expenses and Supplies spending and 70 percent budget usage, with the original alert still present
    When the owner corrects the expense to USD 40.00 again
    Then both roles see USD 40.00 expenses and Supplies spending and 80 percent budget usage, with only the original alert and no duplicate
    And at every checkpoint the dashboard, report and complete CSV reflect the same committed April figures in USD, with no income or other category spending

  @FEAT-003 @FAC-004 @approved_accessibility_matrix
  Scenario: Both roles complete reporting by keyboard without relying on charts
    Given the approved accessibility criteria and browser and device matrix are available
    And the owner and finance staff member each start with an independent copy of the February ledger
    When each role signs in and uses the keyboard to reach the month control and select February 2024 on the dashboard and report
    Then the dashboard is the landing page, controls have accessible names, and focus is visible and moves logically without traps
    And each person can read weekly spans and figures, category amounts, totals and budget usage without chart graphics or colors
    When each person opens the transaction form by keyboard and tries to save a February Supplies expense with a zero amount
    Then the form explains that the amount must be positive, associates the error with the amount field, retains the other input and allows correction without a pointer
    And nothing is saved until the amount is corrected
    When each person corrects the amount to 5.00, saves once and returns to February to export by keyboard
    Then confirmation is perceivable and both reporting views show USD 300.00 income, USD 105.00 expenses and USD 15.00 in Supplies
    And each person receives a complete CSV with the same February figures and meets the approved criteria on the approved browser and device matrix

  @FEAT-003 @FAC-004 @approved_accessibility_matrix @controlled_reporting_errors
  Scenario: Both roles recover from report and export errors without losing their month
    Given the approved accessibility criteria and browser and device matrix are available
    And an isolated staging workspace can temporarily fail one report load and one export for February 2024
    When each role opens the February report and the load fails
    Then useful error feedback is perceivable and retry is reachable by keyboard with visible focus
    When each role retries after recovery and then requests the export while the export failure is active
    Then the February report shows the expected figures and the failed export produces neither a file nor a success confirmation
    When each role retries the export using the keyboard after recovery
    Then February remains selected and the complete spreadsheet reconciles with the February report

  @FEAT-003 @FAC-005 @approved_baseline_protocol
  Scenario: Both roles sign off on equivalent timed monthly reporting work
    Given the owner and finance staff have approved the period, currency, cutover, CSV detail, equivalent scope and timing boundaries
    And they have checked that an eligible app month after cutover contains all source records against an independent tally
    When they time one actual manual reporting month and the equivalent app preparation using the same agreed start and stop events
    Then each run records its period, source volume, elapsed time, deviations and completed deliverables
    And the in-app report and complete CSV reconcile by period, currency, totals and category to the independent source tally
    And the owner and finance staff both record their decisions on reconciliation and the measured comparison
    And product success requires the measured app preparation time to be at most half the positive measured manual baseline
