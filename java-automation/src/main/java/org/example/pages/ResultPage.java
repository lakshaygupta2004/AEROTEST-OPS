package org.example.pages;
import org.example.models.*;
import org.example.utils.*;
import org.openqa.selenium.*;
import java.time.Duration;
import java.util.*;
public final class ResultPage {
    public enum AvailabilityStatus {FLIGHTS_AVAILABLE, NO_FLIGHTS_AVAILABLE, RESULT_ERROR}
    private final WebDriver d;
    private final By cards = By.cssSelector("div.right-searchbarbtm, [data-testid*='flight-card']");
    private final By noFlights = By.xpath("//*[not(*) and contains(translate(normalize-space(.),'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'),'no flight')]");
    public ResultPage(WebDriver d) {
        this.d = d;
    }
    public boolean displayed() {
        try {
            return new org.openqa.selenium.support.ui.WebDriverWait(d, Duration.ofSeconds(15)).until(driver ->
                    isResultsUrl() || hasVisible(cards) || hasVisible(noFlights));
        } catch (org.openqa.selenium.TimeoutException e) {
            return false;
        }
    }
    public AvailabilityStatus getAvailabilityStatus() {
        try {
            return new org.openqa.selenium.support.ui.WebDriverWait(d, Duration.ofSeconds(
                    Long.parseLong(ConfigReader.get("explicit.wait.seconds")))).until(driver -> {
                if (isResultsUrl() && hasVisible(noFlights)) return AvailabilityStatus.NO_FLIGHTS_AVAILABLE;
                if (isResultsUrl() && !getFlightCards().isEmpty()) return AvailabilityStatus.FLIGHTS_AVAILABLE;
                return null;
            });
        } catch (org.openqa.selenium.TimeoutException e) {
            return AvailabilityStatus.RESULT_ERROR;
        }
    }
    public List<WebElement> getFlightCards() {
        return d.findElements(cards).stream().filter(WebElement::isDisplayed).toList();
    }
    public int count() {
        return getFlightCards().size();
    }
    public WebElement selectFlightDynamically() {
        List<WebElement> x = getFlightCards();
        if (x.isEmpty()) throw new org.openqa.selenium.NoSuchElementException("No flight cards");
        return x.get(0);
    }
    public FlightDetails captureSelectedFlightDetails(WebElement card) {
        String text = card.getText();
        return new FlightDetails(line(text, 0), line(text, 1), "", "", "", "", "", "", firstPrice(text), "");
    }
    private String line(String x, int n) {
        String[] a = x.split("\r");
        return a.length > n ? a[n].trim() : "";
    }
    private double firstPrice(String text) {
        try {
            return PriceUtils.parse(text);
        } catch (Exception e) {
            return 0;
        }
    }
    public boolean parameter(String name, String expected) {
        return d.getCurrentUrl().toLowerCase().contains(name.toLowerCase() + "=" + expected.toLowerCase());
    }
    public String summary() {
        String summary = d.findElements(By.cssSelector(".search-summary,[data-testid*='summary']")).stream()
                .filter(WebElement::isDisplayed)
                .map(WebElement::getText)
                .findFirst()
                .orElse("");
        return summary.isBlank() && isResultsUrl() ? d.getCurrentUrl() : summary;
    }
    private boolean isResultsUrl() {
        String url = d.getCurrentUrl().toLowerCase(Locale.ROOT);
        return url.contains("/onewaytrip?") || url.contains("/roundtrip?");
    }
    private boolean hasVisible(By by) {
        return d.findElements(by).stream().anyMatch(WebElement::isDisplayed);
    }
}
