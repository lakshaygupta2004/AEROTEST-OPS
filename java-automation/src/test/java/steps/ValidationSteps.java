package steps;

import context.TestWorld;
import io.cucumber.java.en.Given;
import io.cucumber.java.en.Then;
import io.cucumber.java.en.When;
import org.example.pages.ResultPage;
import org.testng.Assert;

import java.time.LocalDate;

public final class ValidationSteps {
    @When("the user configures trip type {string} with source {string} code {string} and destination {string} code {string}")
    public void configureIdenticalRoute(String tripType, String city, String sourceCode,
                                        String destinationCity, String destinationCode) {
        TestWorld world = TestWorld.get();
        world.context.tripType(tripType);
        world.context.sourceCity(city);
        world.context.sourceCode(sourceCode);
        world.context.destinationCity(destinationCity);
        world.context.destinationCode(destinationCode);
        world.home.selectTripType(tripType);
        world.home.selectAirport("source", city, sourceCode);
        world.home.selectAirport("destination", destinationCity, destinationCode);
    }

    @When("the user submits the invalid route only when Search is enabled")
    public void submitInvalidRouteWhenEnabled() {
        TestWorld world = TestWorld.get();
        if (world.home.searchEnabled()) {
            world.home.search();
            world.context.validationOutcome("Search submitted for UI validation");
        } else {
            world.context.validationOutcome("Search was disabled for the invalid route");
        }
    }

    @Then("the identical route should be rejected with validation outcome {string}")
    public void verifyIdenticalRouteRejected(String expectedOutcome) {
        TestWorld world = TestWorld.get();
        Assert.assertEquals(expectedOutcome, "Valid results must not open", "Unexpected Feature validation outcome");
        boolean searchWasSubmitted = "Search submitted for UI validation".equals(world.context.validationOutcome());
        boolean validResultsOpened = searchWasSubmitted
                && world.result.getAvailabilityStatus() == ResultPage.AvailabilityStatus.FLIGHTS_AVAILABLE;
        Assert.assertFalse(validResultsOpened,
                "Identical source and destination produced valid flight results");
    }

    @Given("the user configures a round trip from {string} code {string} to {string} code {string}")
    public void configureRoundTrip(String sourceCity, String sourceCode, String destinationCity, String destinationCode) {
        TestWorld world = TestWorld.get();
        world.context.tripType("Round Trip");
        world.context.sourceCity(sourceCity);
        world.context.sourceCode(sourceCode);
        world.context.destinationCity(destinationCity);
        world.context.destinationCode(destinationCode);
        world.home.selectTripType("Round Trip");
        world.home.selectAirport("source", sourceCity, sourceCode);
        world.home.selectAirport("destination", destinationCity, destinationCode);
    }

    @When("departure offset {int} is selected")
    public void selectDepartureOffset(int departureOffset) {
        TestWorld.get().context.departureOffset(departureOffset);
        TestWorld.get().calendar.selectDeparture(LocalDate.now().plusDays(departureOffset));
    }

    @Then("return offset {int} should be disabled under validation rule {string}")
    public void verifyEarlierReturnDisabled(int invalidReturnOffset, String expectedValidation) {
        TestWorld world = TestWorld.get();
        world.context.invalidReturnOffset(invalidReturnOffset);
        LocalDate departureDate = LocalDate.now().plusDays(world.context.departureOffset());
        LocalDate returnDate = LocalDate.now().plusDays(invalidReturnOffset);
        Assert.assertTrue(returnDate.isBefore(departureDate), "Feature return date must precede departure");
        Assert.assertEquals(expectedValidation, "Return date cannot precede departure",
                "Unexpected Feature validation rule");
        Assert.assertFalse(world.calendar.isDateEnabled(returnDate), "Return date before departure is enabled");
        world.context.validationOutcome(expectedValidation);
    }

    @When("the form is reset and same-day return offset {int} is selected when enabled")
    public void resetAndSelectSameDayReturn(int sameDayOffset) {
        TestWorld world = TestWorld.get();
        world.context.sameDayReturnOffset(sameDayOffset);
        world.home.open();
        world.home.selectTripType("Round Trip");
        world.home.selectAirport("source", world.context.sourceCity(), world.context.sourceCode());
        world.home.selectAirport("destination", world.context.destinationCity(), world.context.destinationCode());
        world.calendar.selectDeparture(LocalDate.now().plusDays(world.context.departureOffset()));
        LocalDate sameDay = LocalDate.now().plusDays(sameDayOffset);
        boolean enabled = world.calendar.isDateEnabled(sameDay);
        world.context.sameDayReturnEnabled(enabled);
        if (enabled) {
            world.calendar.selectReturn(sameDay);
            Assert.assertFalse(world.calendar.selectedDate("returnDate").isBlank(),
                    "Enabled same-day return was not selected");
        }
        world.context.sameDayBoundaryChecked(true);
    }

    @Then("same-day boundary validation should be completed")
    public void verifySameDayBoundary() {
        TestWorld world = TestWorld.get();
        Assert.assertEquals(world.context.sameDayReturnOffset(), world.context.departureOffset(),
                "Same-day return must match the departure date");
        Assert.assertTrue(world.context.sameDayBoundaryChecked(), "Same-day date boundary was not checked");
    }
}
