Feature: FEAT-002 Transactions, Categories, and Audit History
  The owner and staff share financial records in one business workspace.

  @FEAT-002 @FAC-001 @downstream_reporting
  Scenario: Owner and staff see each other's entries in the correct month
    Given the owner and a staff member are signed in separately to the same business
    And installed reporting shows income and spending for April and May 2030
    When the owner saves 250.00 in April income for a Workshop payment without selecting a category
    Then the staff member sees the Workshop payment on the first refresh of April after the save is confirmed
    And April income rises from 1200.00 to 1450.00 while April spending stays at 80.00
    When the staff member saves a 30.00 Replacement cable expense in Supplies in May
    Then the owner sees the Replacement cable on the first refresh of May after the save is confirmed
    And May spending rises from 40.00 to 70.00 while May income stays at 1400.00
    And May's expense does not change April's totals

  @FEAT-002 @FAC-001 @prototype_finance_rules
  Scenario: A keyboard user can find and correct unsaved transaction errors
    Given a staff member is viewing May 2030 transactions under the non-production finance rules
    When the staff member opens the new transaction form using the keyboard
    Then focus moves into the form and remains in the dialog while it is open
    When the staff member enters Cable organizer with zero amount and no category and submits using the keyboard
    Then the Amount and Category fields each have associated feedback
    And focus moves to the first field with an error and the entered description is retained
    When the staff member corrects the amount and selects Supplies but submits without a date
    Then the Date field has associated feedback and receives focus
    When the staff member closes the form and refreshes May
    Then there is no Cable organizer entry and the active records are unchanged

  @FEAT-002 @FAC-002
  Scenario: Both roles can create and rename shared categories
    Given the owner and a staff member have separate sessions in the same workspace
    When the owner creates Mileage
    Then the staff member sees Mileage on a fresh read
    When the owner renames Mileage to Local mileage
    Then the staff member sees Local mileage and no longer sees Mileage on a fresh read
    When the staff member creates Stationery
    Then the owner sees Stationery on a fresh read
    When the staff member renames Stationery to Office stationery
    Then the owner sees Office stationery and no longer sees Stationery on a fresh read

  @FEAT-002 @FAC-002 @downstream_reporting
  Scenario: Moving an expense recalculates its old and new scopes
    Given Train fare contributes 80.00 to Travel in April and Printer paper contributes 40.00 to Supplies in May
    And installed reporting can show both monthly and category spending
    When the staff member moves Train fare to Supplies on May 1 without changing its amount
    Then the confirmed change removes Train fare from April and shows it once in May under Supplies
    And on the first fresh read, April Travel and April spending are both 0.00
    And May Supplies and May spending are both 120.00
    And income for both months and spending in unaffected category scopes are unchanged

  @FEAT-002 @FAC-002
  Scenario: An older edit cannot replace a newer transaction
    Given the staff member opens Printer paper for editing before the owner updates it to 55.00
    When the staff member tries to save the older edit at 60.00
    Then the staff member is told the record changed and must review the current record before trying again
    And a fresh read still shows Printer paper at 55.00

  @FEAT-002 @FAC-002
  Scenario: An older delete cannot remove a newer transaction
    Given the staff member opens the confirmation to delete Printer paper before the owner updates it to 55.00
    When the staff member confirms the older deletion
    Then the staff member is told the record changed and must review the current record before trying again
    And a fresh read still shows Printer paper as an active expense at 55.00

  @FEAT-002 @FAC-003 @approved_audit_access @approved_retention @downstream_reporting
  Scenario: An approved reviewer can trace an edit and the subsequent deletion
    Given approved reviewer access and retention rules are configured in an isolated workspace with reporting installed
    And Printer paper is an active May Supplies expense of 40.00
    When the staff member updates Printer paper to 55.00
    Then on the first audit refresh after confirmation the authorized reviewer sees 40.00 before and 55.00 after
    And both snapshots show that the May 1 date, Supplies category and Printer paper description stayed the same
    And the edit identifies Riley Staff and shows the change at 10:00 UTC on May 3, 2030
    When the owner deletes Printer paper while its audit evidence is still within approved retention
    Then Printer paper no longer appears in active May records and both May Supplies spending and total May spending fall from 55.00 to 0.00
    And May income stays at 1400.00
    And the authorized reviewer can still see the edit and the deletion, including the deleted 55.00 value and Morgan Owner as the person who deleted it at 10:05 UTC on May 3, 2030
    And the deletion has no resulting active values

  @FEAT-002 @FAC-003
  Scenario: A signed-in reviewer without approval cannot read audit history
    Given no reviewer roles have been approved or enabled in this workspace
    And Riley Staff's confirmed change to Printer paper from 40.00 to 55.00 has recorded audit evidence
    When Casey Staff signs in separately, opens the audit page and attempts to read audit history directly
    Then the navigation does not offer audit history and both attempts are denied without exposing transaction values

  @FEAT-002 @FAC-004 @controlled_write_failure
  Scenario: Failure to record the audit event rolls back an expense move
    Given a disposable transactional workspace can fail the next audit write during an expense move
    And Train fare and its related records are captured before the move
    When the staff member moves Train fare from April Travel to May Supplies and the audit write fails
    Then the move is not confirmed and the workspace reports a failure without exposing internal details
    And a fresh read shows the original date, category, amount and version with no new audit event
    And neither month's active spending changes, and any installed budget records remain unchanged

  @FEAT-002 @FAC-004 @controlled_write_failure @downstream_budget
  Scenario: Failure while evaluating the budget rolls back an expense increase
    Given a disposable transactional workspace has synchronous budget evaluation installed with a controlled failure after a related write
    And Printer paper contributes 40.00 toward a 60.00 May Supplies budget with no threshold alerts
    When the owner raises Printer paper to 55.00 and budget evaluation fails after writing the threshold alert
    Then the edit is not confirmed and the workspace reports a failure without exposing internal details
    And Printer paper remains at 40.00 and its original version, with May Supplies spending still at 40.00
    And no new edit event, threshold alert or partial budget change remains

  @FEAT-002 @FAC-004 @approved_retention @approved_audit_access
  Scenario: Approved disposal preserves evidence within retention and under hold
    Given approved retention and disposal rules with a measurable boundary and an authorized operator in an isolated workspace
    And deleted Printer paper evidence and held Train fare evidence are within retention
    When the operator checks the evidence immediately before the approved disposal boundary for Printer paper
    Then both records remain available to the authorized reviewer and neither transaction is active
    When both records have reached the approved retention boundary and the operator runs the authorized process
    Then eligible Printer paper evidence is disposed of and applicable copies follow the approved lifecycle
    And Train fare evidence and its applicable copies remain protected under the legal hold

  @FEAT-002 @FAC-004 @approved_retention @approved_audit_access @approved_restore
  Scenario: A restore does not re-expose evidence already disposed of
    Given an approved restore procedure and a permitted backup from before Printer paper evidence was disposed of
    And the current disposition and hold records show that Printer paper was disposed of and Train fare remains on legal hold
    When an authorized operator restores the backup into isolation and reconciles current reviewer access, dispositions and holds
    Then access stays closed until reconciliation is complete and the operator approves reopening
    And after approval, eligible disposed evidence is not exposed or reintroduced as an active transaction
    And the authorized reviewer can still read the held Train fare evidence without the transaction becoming active again

  @FEAT-002 @FAC-004 @approved_retention @approved_audit_access @approved_restore @post_restore_denial_policy
  Scenario: A signed-in reviewer excluded by the restored policy cannot read held evidence
    Given an approved isolated restore has reopened after reconciling dispositions and holds
    And the applied reviewer policy allows one role and excludes another signed-in role
    And an approved reviewer can read the held Train fare evidence
    When a person with the excluded role signs in separately and attempts to read the held evidence
    Then access is denied without exposing the held transaction values
