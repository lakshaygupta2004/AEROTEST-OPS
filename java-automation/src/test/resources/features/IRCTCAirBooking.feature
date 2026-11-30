@irctc-air @e2e
Feature: IRCTC Air flight search and booking validation
  As a business stakeholder
  I want flight search and fare behavior described with visible datasets
  So that requirements, database entry, retrieval, and UI validation are understandable without Java code

  Background:
    Given the IRCTC Air application is open

  @smoke @search @database
  Scenario Outline: Search one-way flights using verified database search data
    Given search data for dataset "<datasetKey>" is entered into the database with trip type "<tripType>", source "<sourceCity>" code "<sourceCode>", destination "<destinationCity>" code "<destinationCode>", departure offset <departureOffset>, <adults> adults, <children> children, <infants> infants, class "<travelClass>", fallbacks "<fallbackClasses>", fare strategy "<fareStrategy>" and expected outcome "<expectedOutcome>"
    And database search data for dataset "<datasetKey>" is retrieved and verified against the Feature values
    When the user searches flights using database dataset "<datasetKey>"
    Then flight results for source "<sourceCode>" and destination "<destinationCode>" should reach expected outcome "<expectedOutcome>"
    Examples:
      | datasetKey        | tripType | sourceCity | sourceCode | destinationCity | destinationCode | departureOffset | adults | children | infants | travelClass | fallbackClasses | fareStrategy    | expectedOutcome                                      |
      | one_way_mumbai_1  | One Way  | Mumbai     | BOM        | New Delhi       | DEL             | 3               | 1      | 0        | 0       | Economy     |                 | LOWEST_PRICE    | Record flights available, no flights available, or result error |
      | one_way_chennai_2 | One Way  | Chennai    | MAA        | Bengaluru       | BLR             | 5               | 2      | 1        | 0       | Business    | Economy         | FIRST_AVAILABLE | Record flights available, no flights available, or result error |
      | one_way_hyd_3     | One Way  | Hyderabad  | HYD        | Goa             | GOI             | 7               | 1      | 0        | 0       | Economy     |                 | LOWEST_PRICE    | Record flights available, no flights available, or result error |

  @regression @roundtrip @search @database
  Scenario Outline: Search round-trip flights using verified database search data
    Given search data for dataset "<datasetKey>" is entered into the database with trip type "<tripType>", source "<sourceCity>" code "<sourceCode>", destination "<destinationCity>" code "<destinationCode>", departure offset <departureOffset>, return offset <returnOffset>, <adults> adults, <children> children, <infants> infants, class "<travelClass>" and fallbacks "<fallbackClasses>"
    And database search data for dataset "<datasetKey>" is retrieved and verified against the Feature values
    When the user searches flights using database dataset "<datasetKey>"
    Then flight results for source "<sourceCode>" and destination "<destinationCode>" should be displayed
    Examples:
      | datasetKey      | tripType   | sourceCity | sourceCode | destinationCity | destinationCode | departureOffset | returnOffset | adults | children | infants | travelClass | fallbackClasses |
      | round_del_bom_1 | Round Trip | New Delhi  | DEL        | Mumbai          | BOM             | 3               | 6            | 1      | 1        | 0       | Economy     | Business        |
      | round_maa_hyd_2 | Round Trip | Chennai    | MAA        | Hyderabad       | HYD             | 8               | 12           | 2      | 0        | 0       | Economy     |                 |

  @regression @validation
  Scenario Outline: Validate identical source and destination
    When the user configures trip type "<tripType>" with source "<city>" code "<code>" and destination "<city>" code "<code>"
    And the user submits the invalid route only when Search is enabled
    Then the identical route should be rejected with validation outcome "<expectedOutcome>"
    Examples:
      | tripType | city      | code | expectedOutcome             |
      | One Way  | Mumbai    | BOM  | Valid results must not open |
      | One Way  | Chennai   | MAA  | Valid results must not open |
      | One Way  | Hyderabad | HYD  | Valid results must not open |

  @regression @validation @date-validation
  Scenario Outline: Validate round-trip return-date rules
    Given the user configures a round trip from "<sourceCity>" code "<sourceCode>" to "<destinationCity>" code "<destinationCode>"
    When departure offset <departureOffset> is selected
    Then return offset <invalidReturnOffset> should be disabled under validation rule "<expectedValidation>"
    When the form is reset and same-day return offset <sameDayOffset> is selected when enabled
    Then same-day boundary validation should be completed
    Examples:
      | sourceCity | sourceCode | destinationCity | destinationCode | departureOffset | invalidReturnOffset | sameDayOffset | expectedValidation                   |
      | Hyderabad  | HYD        | Goa             | GOI             | 10              | 7                   | 10            | Return date cannot precede departure |
      | Chennai    | MAA        | Mumbai          | BOM             | 12              | 9                   | 12            | Return date cannot precede departure |

  @regression @fare @booking
  Scenario Outline: Validate dynamic fares and login entry point
    Given the user searches "<tripType>" flights from "<sourceCity>" code "<sourceCode>" to "<destinationCity>" code "<destinationCode>" after <departureOffset> days for <adults> adults, <children> children and <infants> infants in "<travelClass>" class with fallbacks "<fallbackClasses>"
    When the first available flight is selected and fare options are opened
    Then every displayed fare name should be present and every fare price should be positive
    When a fare is selected using strategy "<fareStrategy>" and booked
    Then the login popup should contain all required entry controls
    Examples:
      | tripType | sourceCity | sourceCode | destinationCity | destinationCode | departureOffset | adults | children | infants | travelClass | fallbackClasses | fareStrategy    |
      | One Way  | Mumbai     | BOM        | New Delhi       | DEL             | 3               | 1      | 0        | 0       | Economy     |                 | LOWEST_PRICE    |
      | One Way  | Chennai    | MAA        | Bengaluru       | BLR             | 5               | 1      | 0        | 0       | Business    | Economy         | FIRST_AVAILABLE |
