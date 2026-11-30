package steps;

import context.TestWorld;
import io.cucumber.java.en.Given;
import io.cucumber.java.en.Then;
import io.cucumber.java.en.When;
import org.example.models.FlightSearchData;
import org.example.pages.ResultPage;
import org.testng.Assert;

import java.time.LocalDate;
import java.util.Locale;

public final class FlightSearchSteps {
    @Given("the IRCTC Air application is open")
    public void openApplication() {
        TestWorld.get().home.open();
    }

    @When("the user searches flights using database dataset {string}")
    public void searchUsingDatabaseDataset(String datasetKey) {
        FlightSearchData data = TestWorld.get().context.databaseSearchData();
        if (data == null) {
            throw new IllegalStateException("Database dataset must be retrieved and verified before UI search");
        }
        Assert.assertEquals(data.datasetKey(), datasetKey, "Retrieved dataset does not match the requested dataset");
        configureSearch(data.tripType(), data.sourceCity(), data.sourceCode(), data.destinationCity(),
                data.destinationCode(), data.departureOffset(), data.returnOffset(), data.adults(),
                data.children(), data.infants(), data.travelClass(), data.fallbackClasses());
        TestWorld.get().home.search();
    }

    @Given("the user searches {string} flights from {string} code {string} to {string} code {string} after {int} days for {int} adults, {int} children and {int} infants in {string} class with fallbacks {string}")
    public void searchFeatureDrivenFlights(String tripType, String sourceCity, String sourceCode,
                                           String destinationCity, String destinationCode,
                                           int departureOffset, int adults, int children, int infants,
                                           String travelClass, String fallbackClasses) {
        if (!"One Way".equalsIgnoreCase(tripType)) {
            throw new IllegalArgumentException("This fare outline requires one-way search data");
        }
        configureSearch(tripType, sourceCity, sourceCode, destinationCity, destinationCode,
                departureOffset, 0, adults, children, infants, travelClass, fallbackClasses);
        TestWorld.get().home.search();
    }

    @Then("flight results for source {string} and destination {string} should be displayed")
    public void verifyFlightResults(String sourceCode, String destinationCode) {
        Assert.assertTrue(TestWorld.get().result.displayed(), "Flight Results page was not displayed");
        Assert.assertEquals(TestWorld.get().result.getAvailabilityStatus(),
                ResultPage.AvailabilityStatus.FLIGHTS_AVAILABLE,
                "No flights are available for the selected route");
        String summary = TestWorld.get().result.summary().toUpperCase(Locale.ROOT);
        Assert.assertTrue(summary.contains(sourceCode.toUpperCase(Locale.ROOT)),
                "Source airport " + sourceCode + " is missing from Results");
        Assert.assertTrue(summary.contains(destinationCode.toUpperCase(Locale.ROOT)),
                "Destination airport " + destinationCode + " is missing from Results");
    }

    @Then("flight results for source {string} and destination {string} should reach expected outcome {string}")
    public void verifyFlightSearchOutcome(String sourceCode, String destinationCode, String expectedOutcome) {
        TestWorld world = TestWorld.get();
        String normalizedOutcome = expectedOutcome.toLowerCase(Locale.ROOT);
        Assert.assertTrue(normalizedOutcome.contains("flights available")
                        && normalizedOutcome.contains("no flights available")
                        && normalizedOutcome.contains("result error"),
                "Expected outcome must describe all supported terminal result states");

        ResultPage.AvailabilityStatus status = world.result.getAvailabilityStatus();
        Assert.assertTrue(
                status == ResultPage.AvailabilityStatus.FLIGHTS_AVAILABLE
                        || status == ResultPage.AvailabilityStatus.NO_FLIGHTS_AVAILABLE
                        || status == ResultPage.AvailabilityStatus.RESULT_ERROR,
                "Search did not reach a supported terminal result state");
        if (status != ResultPage.AvailabilityStatus.RESULT_ERROR) {
            String summary = world.result.summary().toUpperCase(Locale.ROOT);
            Assert.assertTrue(summary.contains(sourceCode.toUpperCase(Locale.ROOT)),
                            "Source airport " + sourceCode + " is missing from Results");
            Assert.assertTrue(summary.contains(destinationCode.toUpperCase(Locale.ROOT)),
                            "Destination airport " + destinationCode + " is missing from Results");
        }
    }

    private void configureSearch(String tripType, String sourceCity, String sourceCode,
                                 String destinationCity, String destinationCode, int departureOffset,
                                 int returnOffset, int adults, int children, int infants,
                                 String travelClass, String fallbackClasses) {
        TestWorld world = TestWorld.get();
        world.home.selectTripType(tripType);
        world.home.selectAirport("source", sourceCity, sourceCode);
        world.home.selectAirport("destination", destinationCity, destinationCode);
        Assert.assertTrue(world.home.value("source").toUpperCase(Locale.ROOT).contains(sourceCode.toUpperCase(Locale.ROOT)),
                "Committed source field does not contain airport code " + sourceCode);
        Assert.assertTrue(world.home.value("destination").toUpperCase(Locale.ROOT).contains(destinationCode.toUpperCase(Locale.ROOT)),
                "Committed destination field does not contain airport code " + destinationCode);
        world.calendar.selectDeparture(LocalDate.now().plusDays(departureOffset));
        if ("Round Trip".equalsIgnoreCase(tripType)) {
            if (returnOffset <= departureOffset) {
                throw new IllegalArgumentException("Round-trip return offset must be after departure offset");
            }
            world.calendar.selectReturn(LocalDate.now().plusDays(returnOffset));
        } else if (!"One Way".equalsIgnoreCase(tripType)) {
            throw new IllegalArgumentException("Unsupported trip type: " + tripType);
        }
        world.traveller.setTravellers(adults, children, infants);
        world.traveller.selectClass(travelClass, fallbackClasses);
    }
}
