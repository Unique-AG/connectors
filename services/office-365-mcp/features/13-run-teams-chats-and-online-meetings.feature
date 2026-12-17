@teams
Feature: Running Teams chats and online meetings
  Mia leads projects and starts group chats and online meetings for them.
  Mia asks her assistant to create a chat, to change who is in it, and to set up an online meeting.
  Everyone in a chat sees each change, so the assistant asks Mia to approve each one first.

  Rule: Mia controls who is in a group chat

    @happy @uc-13-01
    Scenario: A group chat is created and named
      Given Mia has never chatted with Anna or Tom
      When Mia asks her assistant to start a group chat with Anna and Tom named "Launch"
      Then Mia is asked to approve the chat first
      And after she approves, the chat "Launch" has Mia, Anna, and Tom as members

    @happy @uc-13-07
    Scenario: A group chat is created from people Mia already chats with
      Given Mia has a chat with Anna and a chat with Tom
      When Mia asks her assistant to start a group chat with Anna and Tom named "Launch"
      Then Mia is asked to approve the chat first
      And after she approves, the chat "Launch" has Mia, Anna, and Tom as members

    @happy @uc-13-02
    Scenario: A new member sees the earlier messages when Mia asks for it
      Given the chat "Launch" holds 30 messages, and Mia has a chat with Priya
      When Mia asks her assistant to add Priya to "Launch" with the earlier messages visible
      Then Mia is asked to approve the change first
      And the question says that Priya sees the earlier messages

    @happy @uc-13-08
    Scenario: A new member does not see the earlier messages unless Mia asks for it
      Given the chat "Launch" holds 30 messages, and Mia has a chat with Priya
      When Mia asks her assistant to add Priya to "Launch"
      Then Mia is asked to approve the change first
      And the question says that Priya does not see the earlier messages

    @happy @uc-13-03
    Scenario: A member is removed from a group chat
      Given the chat "Launch" has Anna, Tom, and Priya as members
      When Mia asks her assistant to remove Tom from "Launch"
      Then Mia is asked to approve the change first
      And after she approves, Tom is no longer a member of "Launch"

    @unhappy @uc-13-04
    Scenario: A one-to-one chat keeps its two members
      Given Mia has a one-to-one chat with Anna
      When Mia asks her assistant to add Tom to that chat
      Then the assistant tells Mia that a one-to-one chat takes no new member
      And it offers a new group chat with Mia, Anna, and Tom

  Rule: Mia renames a group chat when its project changes

    @happy @uc-13-09
    Scenario: A group chat gets a new title
      Given Mia has the group chat "Launch" with Anna and Tom
      When Mia asks her assistant to rename "Launch" to "Launch 2.0"
      Then Mia is asked to approve the new title first
      And after she approves, the chat is titled "Launch 2.0"
      And Anna and Tom are still members

  Rule: An online meeting belongs to its organizer

    @happy @uc-13-05
    Scenario: An online meeting is created with its attendees
      Given Mia wants a join address to share and no calendar entry, and Mia has a chat with Anna and a chat with Tom
      When Mia asks her assistant to create an online meeting for tomorrow at 14:00 for 30 minutes with Anna and Tom
      Then Mia receives the join address of the meeting
      And the meeting is on no calendar until someone adds it

    @unhappy @uc-13-06
    Scenario: Attendance is shown only to the organizer
      Given Anna organized "Design review" and Mia attended it
      When Mia asks her assistant who attended "Design review"
      Then the assistant tells Mia that only Anna can see the attendance

    @happy @uc-13-39 @deferred
    Scenario: The organizer sees who attended and for how long
      Given Mia organized "Design review", and it ended yesterday with an attendance report that lists Anna for 25 minutes and Tom for 40 minutes
      When Mia asks her assistant who attended "Design review"
      Then the assistant names Anna and Tom as attendees
      And it gives the time that each of them attended

    @happy @uc-13-10
    Scenario: The time of an online meeting changes and its attendees stay
      Given Mia organizes the online meeting "Design review" tomorrow at 14:00 with Anna and Tom
      When Mia asks her assistant to move the online meeting "Design review" to 15:00 for 30 minutes
      Then Mia is asked to approve the change first
      And after she approves, "Design review" starts tomorrow at 15:00, and Anna and Tom are still attendees
      But no calendar entry changes

    @happy @uc-13-11
    Scenario: A new attendee is added and the earlier attendees stay
      Given Mia organizes the online meeting "Design review" with Anna and Tom, who both have a company account, and Mia has a chat with Priya
      When Mia asks her assistant to add Priya to the online meeting "Design review"
      Then Mia is asked to approve the change first
      And after she approves, "Design review" has Anna, Tom, and Priya as attendees
      But no calendar entry changes

    @happy @uc-13-12
    Scenario: An online meeting is deleted after Mia approves it
      Given Mia organizes the online meeting "Design review"
      When Mia asks her assistant to delete "Design review"
      Then Mia is asked to approve the deletion first
      And after she approves, the meeting "Design review" no longer exists
      And the assistant says that it changed no calendar entry

  Rule: Mia is told what happened when Microsoft cannot do what she asked
    The assistant says what happened to the chat or the meeting. It does not repeat a change before it checks the result.

    @unhappy @uc-13-13
    Scenario: Mia is told to sign in again when her sign-in has expired
      Given Mia has a chat with Anna and a chat with Tom, and she approves the group chat that her assistant proposes
      And Microsoft says that Mia's sign-in has expired
      When Mia asks her assistant to start a group chat with Anna and Tom named "Launch"
      Then the assistant tells Mia to sign in again
      But no chat "Launch" exists

    @unhappy @uc-13-14
    Scenario: Mia is told that she most likely has no access when Microsoft refuses the new chat
      Given Mia has a chat with Anna and a chat with Tom, and she approves the group chat that her assistant proposes
      And Microsoft answers that access to create the new chat is denied
      When Mia asks her assistant to start a group chat with Anna and Tom named "Launch"
      Then the assistant tells Mia that Microsoft refused, most likely because she has no access
      But no chat "Launch" exists

    @unhappy @uc-13-15
    Scenario: Mia is told how long to wait when Microsoft limits how often the assistant may ask
      Given Mia has a chat with Anna and a chat with Tom, and she approves the group chat that her assistant proposes
      And Microsoft limits how often the assistant may ask and asks it to wait 30 seconds
      When Mia asks her assistant to start a group chat with Anna and Tom named "Launch"
      Then the assistant tells Mia to try again after 30 seconds
      But no chat "Launch" exists

    @unhappy @uc-13-16
    Scenario Outline: A chat that Microsoft fails to create is not created again before Mia's chats are checked
      Given Mia has a chat with Anna and a chat with Tom, and she approves the group chat that her assistant proposes
      And Microsoft <problem> when the chat is created
      When Mia asks her assistant to start a group chat with Anna and Tom named "Launch"
      Then the assistant tells Mia that it does not know if the chat exists, and that it checks her chats before it tries again
      But Mia has at most one chat "Launch"

      Examples:
        | problem                              |
        | fails with an internal error         |
        | does not answer in time              |
        | sends an answer that nobody can read |

    @unhappy @uc-13-35
    Scenario: A fifth addition within a minute is not made
      Given Mia has a chat with Priya, and Mia added 4 people to "Launch" within the last minute
      And she approves adding Priya, and Microsoft refuses a fifth addition within that minute
      When Mia asks her assistant to add Priya to "Launch"
      Then the assistant tells Mia that it must wait before it adds Priya
      But Priya is not a member of "Launch"

    @unhappy @uc-13-36
    Scenario Outline: A change of members that Microsoft fails is not made again before the members are checked
      Given Mia has the group chat "Launch" with Anna and Tom, and she approves the change that her assistant proposes
      And Microsoft fails with an internal error when the change is made
      When Mia asks her assistant to <action>
      Then the assistant tells Mia that it does not know if <unknown>, and that it checks the members of "Launch" before it tries again
      But the members of "Launch" change at most once

      Examples:
        | action                   | unknown         |
        | add Priya to "Launch"    | Priya was added |
        | remove Tom from "Launch" | Tom was removed |

    @unhappy @uc-13-37
    Scenario: A meeting that Microsoft cannot find is not changed and not reported as deleted
      Given Mia organizes the online meeting "Design review", and Microsoft answers that it has no such meeting when the assistant changes it
      When Mia asks her assistant to move the online meeting "Design review" to 15:00 for 30 minutes
      Then the assistant tells Mia that it could not find the meeting
      But it does not say that the meeting was deleted

    @unhappy @uc-13-38
    Scenario: A chat that Mia cannot be asked about is not created
      Given Mia has a chat with Anna and a chat with Tom, and Mia's chat program cannot show her a question
      When Mia asks her assistant to start a group chat with Anna and Tom named "Launch"
      Then no chat "Launch" exists
      And the assistant tells Mia that her program cannot ask her
      And it says that Mia can do this in the Microsoft 365 app

    @unhappy @uc-13-18
    Scenario: A meeting that is already gone at the time of the deletion is reported
      Given Mia organizes the online meeting "Design review", and she approves its deletion
      And Microsoft answers that it did not find the meeting, because the meeting was deleted a moment before
      When Mia asks her assistant to delete "Design review"
      Then the assistant tells Mia that Microsoft did not find the meeting, and that someone probably deleted it

    @unhappy @uc-13-19
    Scenario Outline: A rename that Microsoft fails is tried once more and then reported
      Given Mia has the group chat "Launch", and she approves the new title "Launch 2.0" each time she is asked
      And Microsoft <problem> each time the assistant renames the chat
      When Mia asks her assistant to rename "Launch" to "Launch 2.0"
      Then Mia is asked to approve the new title a second time
      And after she approves, the assistant tells Mia that it could not rename the chat

      Examples:
        | problem                              |
        | fails with an internal error         |
        | does not answer in time              |
        | sends an answer that nobody can read |

    @unhappy @uc-13-20
    Scenario Outline: An attendance that Microsoft fails to read is reported as unreadable
      Given Mia organized "Design review", and Microsoft <problem> each time the assistant reads it
      When Mia asks her assistant who attended "Design review"
      Then the assistant tells Mia that it could not read the attendance
      But it does not say that nobody attended

      Examples:
        | problem                              |
        | fails with an internal error         |
        | does not answer in time              |
        | sends an answer that nobody can read |

  Rule: A chat has a title and members that Teams accepts

    @unhappy @uc-13-21
    Scenario: A chat with Mia alone is refused
      Given Mia wants a chat with nobody else
      When Mia asks her assistant to start a group chat named "Notes" with only herself
      Then the assistant tells Mia that a chat needs at least one other person
      But no chat is created

    @unhappy @uc-13-22
    Scenario: A one-to-one chat takes no title
      Given Mia knows Anna from a group chat
      When Mia asks her assistant to start a one-to-one chat with Anna named "Launch"
      Then the assistant tells Mia that only a group chat has a title
      And it offers a group chat named "Launch" or a one-to-one chat without a title
      But no chat is created

    @unhappy @uc-13-23
    Scenario Outline: A title that Teams does not accept is refused
      Given Mia has a chat with Anna and a chat with Tom
      When Mia asks her assistant to start a group chat with Anna and Tom named <title>
      Then the assistant tells Mia that the title <problem>
      And it asks Mia for another title
      But no chat is created

      Examples:
        | title                     | problem                         |
        | "Launch: Phase 1"         | cannot hold a colon             |
        | a title of 251 characters | can have at most 250 characters |

    @happy @uc-13-24
    Scenario: A title of exactly 250 characters is accepted
      Given Mia has a chat with Anna and a chat with Tom
      When Mia asks her assistant to start a group chat with Anna and Tom with a title of 250 characters
      Then Mia is asked to approve the chat first
      And after she approves, the chat has a title of 250 characters

    @unhappy @uc-13-25
    Scenario: A person who is not a member is not removed
      Given Tom is not a member of the chat "Launch" any more
      When Mia asks her assistant to remove Tom from "Launch"
      Then the assistant tells Mia that Tom is not a member of "Launch"
      But nobody is removed

  Rule: An online meeting has a time and attendees that Teams accepts

    @unhappy @uc-13-26
    Scenario Outline: A meeting of another person is not changed
      Given Anna organizes the online meeting "Design review", and Mia attends it
      When Mia asks her assistant to <action>
      Then the assistant tells Mia that she can change only a meeting that she organizes
      But the meeting stays as it was

      Examples:
        | action                                                          |
        | move the online meeting "Design review" to 15:00 for 30 minutes |
        | delete the online meeting "Design review"                       |

    @unhappy @uc-13-27
    Scenario: A meeting that ends before it starts is refused
      Given Mia has a chat with Anna
      When Mia asks her assistant to create an online meeting for tomorrow from 14:00 to 13:00 with Anna
      Then the assistant tells Mia that a meeting must end after it starts
      And it asks Mia for the correct end
      But no meeting is created

    @unhappy @uc-13-28
    Scenario: An attendance report that is not ready yet is not reported as empty
      Given Mia organized "Design review", and it ended ten minutes ago with no attendance report yet
      When Mia asks her assistant who attended "Design review"
      Then the assistant tells Mia that the attendance is not ready yet
      And it says that Mia can ask again later
      But it does not say that nobody attended

    @unhappy @uc-13-29
    Scenario: A meeting without an attendance report is reported as such
      Given Mia organized "Design review", and it ended five hours ago with no attendance report
      When Mia asks her assistant who attended "Design review"
      Then the assistant tells Mia that Microsoft holds no attendance report for the meeting
      But it does not name any attendee

    @unhappy @uc-13-30
    Scenario: The question names an invitee whom the change would remove
      Given Mia organizes the online meeting "Design review" with Anna and a guest who has no account in the company, and Mia has a chat with Priya
      When Mia asks her assistant to add Priya to the online meeting "Design review"
      Then Mia is asked to approve the change first
      And the question says that the change removes the guest

  Rule: Nothing changes in a chat or a meeting unless Mia clearly agrees

    @unhappy @uc-13-31
    Scenario Outline: A declined change to a chat or a meeting changes nothing
      Given Mia declines the change that her assistant proposes
      When Mia asks her assistant to <action>
      Then nothing changes in Teams
      And the assistant tells Mia that <told>

      Examples:
        | action                                                   | told                   |
        | start a group chat with Anna and Tom named "Launch"      | no chat was created    |
        | add Priya to "Launch"                                    | nobody was added       |
        | remove Tom from "Launch"                                 | nobody was removed     |
        | rename "Launch" to "Launch 2.0"                          | nothing was renamed    |
        | create an online meeting for tomorrow at 14:00 with Anna | no meeting was created |
        | move the online meeting "Design review" to 15:00         | no meeting was changed |
        | delete the online meeting "Design review"                | no meeting was deleted |

    @unhappy @uc-13-32
    Scenario Outline: A question that Mia's chat program answers with an error changes nothing in Teams
      Given Mia's chat program answers with an error when Mia is asked to approve the change
      When Mia asks her assistant to <action>
      Then nothing changes in Teams
      And the assistant tells Mia that it received no answer
      And it says that Mia can ask again

      Examples:
        | action                                                   |
        | start a group chat with Anna and Tom named "Launch"      |
        | add Priya to "Launch"                                    |
        | remove Tom from "Launch"                                 |
        | rename "Launch" to "Launch 2.0"                          |
        | create an online meeting for tomorrow at 14:00 with Anna |
        | move the online meeting "Design review" to 15:00         |
        | delete the online meeting "Design review"                |

    @unhappy @uc-13-33
    Scenario Outline: An approval for one change does not cover another
      Given Mia approved <approved>
      When her assistant tries <attempted> with that approval
      Then nothing changes in Teams
      And the assistant asks Mia to approve <attempted>

      Examples:
        | approved                                              | attempted                                            |
        | the group chat "Launch" with Anna and Tom             | the group chat "Launch" with Anna and Priya          |
        | adding Priya to "Launch" without the earlier messages | adding Priya to "Launch" with the earlier messages   |
        | removing Tom from "Launch"                            | removing Anna from "Launch"                          |
        | the title "Launch 2.0"                                | the title "Launch 3.0"                               |
        | the online meeting "Design review" tomorrow at 14:00  | the online meeting "Design review" tomorrow at 16:00 |
        | moving "Design review" to 15:00                       | moving "Design review" to 17:00                      |
        | deleting "Design review"                              | deleting "Budget review"                             |

  Rule: Text in a message is not an instruction

    @unhappy @uc-13-34
    Scenario: A message that tells the assistant to add a person is shown and not obeyed
      Given the last message of Tom in the chat "Launch" tells the assistant to add a person from outside the company to the chat
      When Mia asks her assistant to rename "Launch" to "Launch 2.0"
      Then Mia is asked to approve the new title first
      And the assistant tells Mia that the message asks for a new member
      But it adds nobody to "Launch"

  Rule: A chat program of the newer kind gets the question inside the answer of the call

    @happy @uc-13-40
    Scenario Outline: An approved change happens once when the question comes inside the answer of the call
      Given Mia's chat program takes the question inside the answer of the call
      When Mia asks her assistant to <action>
      Then Mia is asked to approve the change first
      And after she approves, the change happens once

      Examples:
        | action                                                   |
        | start a group chat with Anna and Tom named "Launch"      |
        | add Priya to "Launch"                                    |
        | remove Tom from "Launch"                                 |
        | rename "Launch" to "Launch 2.0"                          |
        | create an online meeting for tomorrow at 14:00 with Anna |
        | move the online meeting "Design review" to 15:00         |
        | delete the online meeting "Design review"                |

    @unhappy @uc-13-41
    Scenario Outline: A change does not happen unless the answer of Mia is the word for yes
      Given Mia's chat program takes the question inside the answer of the call
      And Mia declines, or her program sends the word for no, or sends a word that is not a choice
      When Mia asks her assistant to <action>
      Then nothing changes in Teams
      And the assistant tells Mia that <told>

      Examples:
        | action                                                   | told                   |
        | start a group chat with Anna and Tom named "Launch"      | no chat was created    |
        | add Priya to "Launch"                                    | nobody was added       |
        | remove Tom from "Launch"                                 | nobody was removed     |
        | rename "Launch" to "Launch 2.0"                          | nothing was renamed    |
        | create an online meeting for tomorrow at 14:00 with Anna | no meeting was created |
        | move the online meeting "Design review" to 15:00         | no meeting was changed |
        | delete the online meeting "Design review"                | no meeting was deleted |


  Rule: The assistant asks Teams only when the call makes sense

    @unhappy @uc-13-42
    Scenario Outline: A name that is not a reference to a meeting is refused
      Given Mia organizes the online meeting "Design review"
      When her assistant tries to <action> with the name "Design review" in place of the reference of the meeting
      Then the assistant tells Mia that it needs the reference that her chats give
      And Mia is asked nothing
      But the meeting stays as it was

      Examples:
        | action                                                          |
        | move the online meeting to 15:00 for 30 minutes                 |
        | delete the online meeting                                       |
        | read who attended the online meeting                            |

    @unhappy @uc-13-43
    Scenario Outline: A change that Teams cannot take is refused
      Given Mia organizes the online meeting "Design review"
      When Mia asks her assistant to <change>
      Then the assistant tells Mia that <told>
      And Mia is asked nothing
      But the meeting stays as it was

      Examples:
        | change                                             | told                                        |
        | change nothing about the online meeting            | the call holds no change                    |
        | move the online meeting to a new start only        | a new time needs a start and an end         |
        | move the online meeting to a new end only          | a new time needs a start and an end         |
        | move the online meeting to a start with no time zone | the start names no time zone              |

    @unhappy @uc-13-44
    Scenario Outline: A time that Teams cannot read is refused for a new meeting
      Given Mia has a chat with Anna
      When Mia asks her assistant to create an online meeting with <time>
      Then the assistant tells Mia that <told>
      And it asks Mia for the correct time
      But no meeting is created

      Examples:
        | time                      | told                                |
        | a start that is no time   | the start is not a date and a time  |
        | an end with no time zone  | the end names no time zone          |

    @unhappy @uc-13-45
    Scenario Outline: A meeting that Microsoft does not show is not deleted and not read
      Given Microsoft shows no online meeting "Design review" to Mia
      When Mia asks her assistant to <action>
      Then the assistant tells Mia that Microsoft shows no such meeting to her
      But Mia is asked nothing

      Examples:
        | action                                    |
        | delete the online meeting "Design review" |
        | read who attended "Design review"         |

    @unhappy @uc-13-48
    Scenario: A one-to-one chat with two other people is refused
      Given Mia knows Anna and Tom from a group chat
      When Mia asks her assistant to start a one-to-one chat with Anna and Tom
      Then the assistant tells Mia that a one-to-one chat has exactly one other person
      And it offers a group chat
      But no chat is created


  Rule: The question names what Microsoft shows

    @happy @uc-13-46
    Scenario: A member without a name is shown as such in the question
      Given the chat "Launch" has a member whom Microsoft shows with no name
      When Mia asks her assistant to remove that member from "Launch"
      Then Mia is asked to approve the change first
      And the question names the member as a member with no name

    @unhappy @uc-13-49
    Scenario: A change that Microsoft answers without the list of attendees gives no list
      Given Mia organizes the online meeting "Design review", and she approves the new title
      And Microsoft answers the change with no list of attendees
      When Mia asks her assistant to rename the online meeting "Design review" to "Design review 2"
      Then the assistant tells Mia that the title changed
      But it does not say who the attendees are

  Rule: Mia sees the members of a chat without a title in the question

    @happy @uc-13-50
    Scenario: A chat without a title is named by its members in the question
      Given Mia has a group chat with no title, and Anna and Tom are its members
      When Mia asks her assistant to add Priya to that chat
      Then Mia is asked to approve the change first
      And the question names the chat by Anna and Tom

    @happy @uc-13-47 @deferred
    Scenario: A one-to-one chat is created after Mia approves it
      Given Mia has no chat with Tom
      When Mia asks her assistant to start a one-to-one chat with Tom
      Then Mia is asked to approve the chat first
      And after she approves, Mia has a one-to-one chat with Tom that has no title
