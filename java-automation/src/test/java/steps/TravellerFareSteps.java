package steps;

import context.TestWorld;
import io.cucumber.java.en.Then;
import io.cucumber.java.en.When;
import org.example.models.FareDetails;
import org.openqa.selenium.TimeoutException;
import org.openqa.selenium.WebElement;
import org.openqa.selenium.support.ui.WebDriverWait;
import org.testng.Assert;

import java.time.Duration;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

public final class TravellerFareSteps {
    @When("the first available flight is selected and fare options are opened")
    public void selectFlightAndOpenFareOptions() {
        TestWorld world = TestWorld.get();
        Assert.assertEquals(world.result.getAvailabilityStatus(),
                org.example.pages.ResultPage.AvailabilityStatus.FLIGHTS_AVAILABLE,
                "Search did not produce available flights before fare selection");
        WebElement card = world.result.selectFlightDynamically();
        world.context.selectedFlightCard(card);
        world.context.selectedFlight(world.result.captureSelectedFlightDetails(card));
        Assert.assertFalse(card.getText().isBlank(), "Selected flight card is blank");
        world.fareSelection.openFor(card);
    }

    @Then("every displayed fare name should be present and every fare price should be positive")
    public void verifyFareDetails() {
        List<FareDetails> fares = TestWorld.get().fareSelection.fares();
        Assert.assertFalse(fares.isEmpty(), "No fare cards are displayed");
        for (FareDetails fare : fares) {
            Assert.assertFalse(fare.fareName().isBlank(), "A displayed fare has no name");
            Assert.assertTrue(fare.farePrice() > 0, "Fare price must be positive for " + fare.fareName());
        }
    }

    @When("a fare is selected using strategy {string} and booked")
    public void selectFareAndBook(String strategy) {
        TestWorld world = TestWorld.get();
        world.context.fareStrategy(strategy);
        FareDetails selected = world.fareSelection.select(strategy);
        Assert.assertTrue(selected.farePrice() > 0, "Selected fare price must be positive");
        world.context.selectedFare(selected);
        List<FareDetails> candidates = new ArrayList<>(world.fareSelection.fares());
        candidates.sort(Comparator.comparingInt(fare -> fare.cardIndex() == selected.cardIndex() ? 0 : 1));
        int attempted = 0;
        for (FareDetails fare : candidates) {
            world.context.selectedFare(fare);
            world.fareSelection.book(fare);
            attempted++;
            Boolean loginPopupDisplayed;
            try {
                loginPopupDisplayed = new WebDriverWait(world.driver, Duration.ofSeconds(10)).until(driver -> {
                    if (world.loginPopup.displayedNow()) return true;
                    if (world.fareSelection.bookingUnavailable()) return false;
                    return null;
                });
            } catch (TimeoutException exception) {
                throw new AssertionError("Booking produced neither a login popup nor an unavailable-fare alert", exception);
            }
            if (loginPopupDisplayed) return;
            world.fareSelection.dismissBookingUnavailable();
            if (!world.fareSelection.fareOptionsDisplayed()) break;
        }
        throw new AssertionError("No displayed fare opened the login popup after trying " + attempted + " fare(s)");
    }

    @Then("the login popup should contain all required entry controls")
    public void verifyLoginPopupControls() {
        TestWorld world = TestWorld.get();
        Assert.assertTrue(world.loginPopup.displayed() && world.loginPopup.hasRequiredControls(),
                "Login popup with required entry controls was not displayed");
    }
}
