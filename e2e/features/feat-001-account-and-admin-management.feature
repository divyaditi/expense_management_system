Feature: FEAT-001 Account and Admin Management

  @FEAT-001 @FAC-001
  Scenario: The owner invites a staff member into the shared workspace
    Given the owner is signed in and the prospective staff member has a separate browser session
    And a controlled mail service captures invitations without sending live mail
    When the owner invites the prospective staff member by email
    And the recipient opens the invitation, enters their name, and chooses their own password
    Then the recipient is prompted to sign in without being signed in automatically
    When the recipient signs in with the chosen password
    Then both people can open and reload the same business workspace in their own sessions
    And both roles are eligible for shared business work without granting staff owner privileges

  @FEAT-001 @FAC-001
  Scenario: Staff cannot manage other staff
    Given an active staff member and the owner are signed in separately
    When the staff member opens Staff Access directly and asks the service to list, invite, or revoke staff
    Then the staff member is denied and no staff details are disclosed
    And the owner's staff list is unchanged and no invitation is sent

  @FEAT-001 @FAC-001
  Scenario: Invalid credentials and uninvited visitors do not gain access
    Given a signed-out visitor is on the sign-in page
    When they submit an existing account's email with the wrong password
    Then sign-in is denied without opening the protected workspace
    When they try to sign in with an uninvited email and attempt to set up an account without an invitation
    Then no account or session is created and a direct request for protected information is denied

  @FEAT-001 @FAC-002
  Scenario: Revocation takes effect on the next protected request
    Given an active staff member has loaded the workspace and remains signed in separately from the owner
    When the owner confirms revocation and the change completes
    And the former staff member makes a protected read and a protected change from that same session
    Then both requests are denied without revealing protected information or making a further change
    And the former staff member is returned to sign-in when the workspace next checks access
    And the owner remains signed in and sees the staff account as revoked

  @FEAT-001 @FAC-002
  Scenario: Missing, expired, and unverified requests do not expose or change data
    Given an isolated workspace with an active owner, staff records, and a controlled session clock
    When a visitor without a session requests the staff list and tries to revoke staff directly
    Then both requests are denied as unauthenticated without exposing staff details
    When the owner signs in and requests the staff list just before the session expires
    Then the owner can see the staff list
    When the clock advances past expiry and the owner requests the list and tries to revoke staff with that same session credential
    Then both requests are denied as unauthenticated without exposing staff details
    When the owner signs in again and tries to revoke staff from the workspace's own origin with a valid session but no request verification token
    Then the change is forbidden and a verified read confirms the targeted staff record is unchanged from before the denied requests

  @FEAT-001 @FAC-003
  Scenario: Only the intended invitation can activate an account, and only once
    Given an unexpired invitation for a pending staff member and a separate expired invitation
    When someone submits a missing or altered link, a link meant for password recovery, or the expired invitation
    Then neither pending account is activated and neither password is changed
    When the intended recipient sets their password using the unexpired invitation
    Then only the account attached to that invitation becomes active
    When someone reopens the used invitation and submits a different password
    Then the link is rejected and the staff member can still sign in with the originally chosen password

  @FEAT-001 @FAC-003
  Scenario: Password recovery does not reveal whether an address is registered
    Given an isolated recovery environment with a fixed database and mail response budget
    And the mail service can hold a response while a recovery request is pending
    When a keyboard user requests recovery for a registered address and for an unregistered address in separate attempts
    Then each submission shows progress and prevents duplicate submission while pending
    And both attempts give the same acknowledgement and move focus to it without revealing account or delivery state
    And any claim that timing cannot distinguish the addresses requires measurements under approved conditions

  @FEAT-001 @FAC-003
  Scenario: A password change invalidates every older session
    Given a staff member is signed in on two browsers and has an unexpired recovery link
    When the staff member sets a new password using that link in a separate browser
    Then the next protected request from each older session is denied
    And the old password no longer signs in while the new password does
    When someone submits the same recovery link again or submits an expired recovery link
    Then the current password and the new session are unchanged

  @FEAT-001 @FAC-003
  Scenario: Stored credentials cannot be read back as passwords or links
    Given a disposable database with synthetic accounts and an authorized read-only storage inspection
    When a staff member sets a password and the workspace issues invitation and recovery links
    Then the stored password is a salted adaptive hash and link records contain verifiers rather than raw link credentials
    And the inspection records only pass or fail evidence without copying secrets into the report

  @FEAT-001 @FAC-004
  Scenario: The owner can see a staff member move through the access states
    Given the owner has sent an invitation
    When the owner opens Staff Access
    Then the invited staff member is shown as pending
    When the recipient accepts the invitation and the owner refreshes Staff Access
    Then the staff member is shown as active
    When the owner revokes access and the change completes
    Then the staff member is shown as revoked and the revoke action is no longer available for that account

  @FEAT-001 @FAC-004
  Scenario: Keyboard users can invite staff and cancel or confirm revocation
    Given the owner is using only the keyboard on Staff Access
    When the owner opens the invitation form
    Then focus moves to the email field and stays inside the dialog while it is open
    When the owner submits an invalid email
    Then the error identifies the field and focus returns to it for correction
    When the owner corrects the email and submits while the mail response is held
    Then the form shows that it is sending and prevents another submission
    When the response is released and the dialog closes
    Then focus returns to the invitation control and the outcome is announced
    When the owner opens the revocation confirmation with the keyboard
    Then focus starts on Cancel and the dialog actions are reachable without tabbing into the page behind it
    When the owner presses Escape
    Then no access changes and focus returns to the revoke control
    When the owner reopens the confirmation and confirms revocation
    Then the outcome is announced and focus moves to the invitation control when the revoke control is removed

  @FEAT-001 @FAC-004
  Scenario: Mail submission failure is actionable without exposing secrets
    Given the owner is inviting staff and a controlled mail service refuses the submission
    When the invitation request completes
    Then the owner is told the invitation exists but the message was not accepted for sending
    And the owner can check the pending account in Staff Access without seeing a private link or provider secret
    And the workspace does not automatically send another invitation or claim that mail was delivered

  @FEAT-001 @FAC-004
  Scenario: Mail submission acceptance is not an inbox delivery guarantee
    Given a controlled mail service accepts a submission without delivering mail to an inbox
    When the owner sends an invitation
    Then the workspace reports acceptance for sending and makes clear that inbox delivery is not confirmed

  @FEAT-001 @FAC-004
  Scenario: Confirm onboarding and recovery with the approved mail service before release
    Given isolated staging with an approved owner provisioning and recovery policy, a verified sender, and a controlled mailbox
    When the reviewer exercises invitation and recovery using the approved mail service and observes the mailbox and delivery diagnostics
    Then the evidence distinguishes submission acceptance, actual receipt, and failure handling without exposing secrets
    And a fake mail response or missing policy approval is not evidence that the release gate passed
