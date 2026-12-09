Feature: FEAT-004 Budgets and Alerts
  The owner and staff share monthly budget limits and in-app alert history.

  @FEAT-004 @FAC-001
  Scenario: Staff can edit both limits set by the owner
    Given the owner and a staff member are signed in separately to the same business
    And June 2030 starts with no spending or budget limits
    When the owner sets June limits of 100.00 for the whole business and 100.00 for Travel
    Then the staff member sees both saved limits with zero usage on the first fresh June budget view
    When the staff member edits the whole-business limit to 120.00
    Then the owner sees the Travel limit still at 100.00 on the first fresh June budget view
    When the staff member edits the Travel limit to 110.00
    Then the owner sees separate June limits of 120.00 for the whole business and 110.00 for Travel with zero usage

  @FEAT-004 @FAC-001
  Scenario: The owner can edit both limits set by staff
    Given the owner and a staff member are signed in separately to the same business
    And June 2030 starts with no spending or budget limits
    When the staff member sets June limits of 100.00 for the whole business and 100.00 for Travel
    Then the owner sees both saved limits with zero usage on the first fresh June budget view
    When the owner edits the Travel limit to 110.00
    Then the staff member sees the whole-business limit still at 100.00 on the first fresh June budget view
    When the owner edits the whole-business limit to 120.00
    Then the staff member sees separate June limits of 120.00 for the whole business and 110.00 for Travel with zero usage

  @FEAT-004 @FAC-001
  Scenario: Editing, moving and deleting an expense updates only affected usage
    Given April 2030 has 10.00 of Supplies spending and May 2030 has a 30.00 Train fare in Travel and 20.00 in Supplies
    And May also has income and a deleted Travel expense
    When the staff member opens the budget views for both months
    Then May usage is 50.00 for the whole business, 30.00 for Travel and 20.00 for Supplies
    And April usage is 10.00 for the whole business and 10.00 for Supplies
    When the staff member changes Train fare to 45.00
    Then the first fresh May budget view after confirmation shows 65.00 for the whole business, 45.00 for Travel and 20.00 for Supplies
    When the staff member moves Train fare from Travel to Supplies without changing the date
    Then the first fresh May budget view shows 65.00 for the whole business, zero for Travel and 65.00 for Supplies
    When the staff member moves Train fare from May 1 to April 30 without changing its category
    Then the first fresh May budget view shows 20.00 for the whole business, zero for Travel and 20.00 for Supplies
    And the first fresh April budget view shows 55.00 for the whole business and 55.00 for Supplies
    When the owner deletes Train fare
    Then the first fresh April budget view shows 10.00 for the whole business and 10.00 for Supplies
    And May usage and all saved limits remain unchanged by the deletion

  @FEAT-004 @FAC-001
  Scenario: A keyboard user can correct an invalid budget limit
    Given the staff member is viewing June 2030 budgets with no limits or spending
    When the staff member opens Set budget limit using the keyboard
    Then focus moves to the scope choice and tabbing stays within the open dialog
    When the staff member chooses Travel and submits a limit of 0.00 using the keyboard
    Then the amount field has associated error feedback and receives focus
    And the selected scope is retained and a fresh budget view shows no saved limit
    When the staff member corrects the limit to 100.00 and saves using the keyboard
    Then the save is confirmed, focus returns to Set budget limit and the Travel limit shows 100.00 with zero usage

  @FEAT-004 @FAC-002
  Scenario: Both roles see distinct warnings and limit alerts at the exact thresholds
    Given the owner and a staff member are signed in separately to the same business
    And the May 2030 whole-business and Travel limits are each 100.00 with 79.99 spent on Travel
    And neither scope has an alert for May
    When the staff member records a 0.01 Travel expense
    Then on the first fresh alert view after confirmation both roles see one 80% warning per scope for May 2030 and no 100% alert
    When the owner records another 20.00 Travel expense
    Then on the first fresh alert view after confirmation both roles see one separate 100% limit alert per scope for May 2030
    And both 80% warnings remain in the shared history

  @FEAT-004 @FAC-002
  Scenario: Reaching the business threshold does not warn for a category below it
    Given the May 2030 whole-business, Travel and Supplies limits are each 100.00 with 79.99 spent on Travel and nothing on Supplies
    When the owner records a 0.01 Supplies expense
    Then on the first fresh alert view only the whole business has an 80% warning for May 2030
    When the staff member moves that expense to Travel without changing its date or amount
    Then on the first fresh alert view Travel has its own 80% warning for May 2030
    And the whole business still has one warning and Supplies has none

  @FEAT-004 @FAC-002 @observed_mail_delivery
  Scenario: Budget workflows produce in-app alerts but never email
    Given the isolated workspace has observable test-only mail delivery with a verified baseline
    And June 2030 starts with no spending or budget limits
    When the owner sets June whole-business and Travel limits of 100.00
    And the staff member edits the whole-business limit to 120.00 and back to 100.00
    And the staff member records a single 100.00 Travel expense and both roles open the shared alert history
    Then both roles see the June warnings and limit alerts for the whole business and Travel
    And no budget action or alert read attempts email delivery or adds a message to the test mailbox

  @FEAT-004 @FAC-002 @observed_mail_delivery
  Scenario: Lowering a budget limit triggers in-app alerts without sending email
    Given the isolated workspace has observable test-only mail delivery with a verified baseline
    And June 2030 starts with no spending, budget limits or alerts
    When the owner sets the June whole-business limit to 150.00
    And the staff member records a 100.00 Travel expense for June
    Then June whole-business spending is still below the 80% warning threshold and there are no June alerts
    When the staff member lowers the existing June whole-business limit to 100.00
    Then on the first fresh alert view after confirmation both roles see one 80% warning and one separate 100% limit alert for the whole business for June 2030
    And neither the email delivery attempt count nor the test mailbox message count has increased from the baseline

  @FEAT-004 @FAC-003
  Scenario: A direct jump records both thresholds in each scope for the new month
    Given May 2030 already has warnings and limit alerts for the whole business and Travel
    And June 2030 has 100.00 limits for both scopes but no spending or alerts
    When the staff member records one 100.00 June Travel expense
    Then the first fresh alert view after confirmation shows exactly one 80% warning and one 100% alert for each June scope
    And the four May alerts remain unchanged

  @FEAT-004 @FAC-003
  Scenario: Spending and limit recrossings preserve the original alerts
    Given May 2030 whole-business and Travel usage is 100.00 against limits of 100.00 with both thresholds already recorded for each scope
    When the staff member reduces the May Travel expense to 79.99 and then restores it to 100.00
    Then the first fresh alert view after each confirmation shows only the four original May alerts
    When the owner raises both limits to 150.00 and then lowers them again to 100.00
    Then fresh budget views show usage dropping below 80% against the higher limits and returning to 100% against the restored limits
    And the four original May alerts keep their original times without duplicate warnings or limit alerts

  @FEAT-004 @FAC-003 @controlled_mysql_concurrency
  Scenario: Overlapping expense saves cannot duplicate a threshold alert
    Given a disposable MySQL workspace can verify overlapping writes for the same reporting month
    And the May 2030 whole-business and Travel limits are each 100.00 with 79.99 spent on Travel and no May alerts
    When the owner and staff member save separate May Travel expenses of 0.01 and 20.00 in overlapping requests
    Then both expenses are saved exactly once and the first fresh budget view after both confirmations shows 100.00 used in each scope
    And the first fresh alert view shows exactly one 80% warning and one 100% alert for each May scope

  @FEAT-004 @FAC-003 @controlled_event_failure
  Scenario: A failed limit alert rolls back the expense edit and its audit evidence
    Given a disposable MySQL workspace can force a limit alert write to fail after a warning is staged in the same save
    And the May 2030 whole-business and Travel limits are each 100.00 with a 79.99 Travel fare and no May alerts
    When the staff member tries to change the Travel fare to 100.00 while the failure is active
    Then the staff member sees a save error rather than a success confirmation
    And the first fresh views still show the Travel fare and both budget usages at 79.99 with no May alerts
    And authorized test evidence shows no audit entry for the failed edit
    When the failure is removed and the staff member retries the edit
    Then the first fresh views show the Travel fare and both budget usages at 100.00 with both alerts for each scope
    And authorized test evidence shows exactly one audit entry for the successful edit
