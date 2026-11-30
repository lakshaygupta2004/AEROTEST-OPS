package org.example.pages;

import org.example.utils.ConfigReader;
import org.openqa.selenium.ElementNotInteractableException;
import org.openqa.selenium.Keys;
import org.openqa.selenium.StaleElementReferenceException;
import org.openqa.selenium.TimeoutException;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.WebElement;
import org.openqa.selenium.support.FindBy;

import java.util.List;
import java.util.Locale;

public final class HomePage extends BasePage {
    private static final int AUTOCOMPLETE_ATTEMPTS = 2;

    @FindBy(id = "One-Way")
    private WebElement oneWayRadio;

    @FindBy(id = "Round-Trip")
    private WebElement roundTripRadio;

    @FindBy(id = "stationFrom")
    private WebElement sourceField;

    @FindBy(id = "stationTo")
    private WebElement destinationField;

    @FindBy(id = "noOfpaxEtc")
    private WebElement travellerAndClassControl;

    @FindBy(css = "button[type='submit']")
    private WebElement searchButton;

    @FindBy(css = "li, [role='option'], [class*='menu-item'], [class*='autocomplete']")
    private List<WebElement> airportSuggestions;

    public HomePage(WebDriver driver) {
        super(driver);
    }

    public void open() {
        driver.get(ConfigReader.get("application.url"));
        visible(sourceField);
    }

    public void selectTripType(String tripType) {
        WebElement radio;
        if ("One Way".equalsIgnoreCase(tripType)) {
            radio = oneWayRadio;
        } else if ("Round Trip".equalsIgnoreCase(tripType)) {
            radio = roundTripRadio;
        } else {
            throw new IllegalArgumentException("Unsupported trip type: " + tripType);
        }

        try {
            radio.click();
        } catch (ElementNotInteractableException exception) {
            javaScriptClick(radio);
        }
        wait.until(driver -> radio.isSelected());
    }

    public void selectAirport(String field, String city, String airportCode) {
        WebElement input = "source".equalsIgnoreCase(field) ? sourceField : destinationField;
        String normalizedCode = airportCode.toUpperCase(Locale.ROOT);
        StaleElementReferenceException staleFailure = null;
        TimeoutException timeoutFailure = null;

        for (int attempt = 0; attempt < AUTOCOMPLETE_ATTEMPTS; attempt++) {
            try {
                selectAirportOnce(input, city, normalizedCode);
                return;
            } catch (StaleElementReferenceException exception) {
                staleFailure = exception;
            } catch (TimeoutException exception) {
                timeoutFailure = exception;
            }
        }

        Throwable cause = staleFailure != null ? staleFailure : timeoutFailure;
        throw new TimeoutException(
                "Airport suggestion or committed value not found for "
                        + normalizedCode + " in field " + field,
                cause);
    }

    private void selectAirportOnce(WebElement input, String city, String airportCode) {
        type(input, city);
        String codeInSuggestion = "(" + airportCode + ")";
        WebElement suggestion = wait.until(driver -> matchingSuggestion(codeInSuggestion));

        try {
            suggestion.click();
        } catch (ElementNotInteractableException exception) {
            javaScriptClick(suggestion);
        }

        input.sendKeys(Keys.TAB);
        wait.until(driver -> {
            String selected = input.getAttribute("value");
            return selected != null && selected.toUpperCase(Locale.ROOT).contains(codeInSuggestion);
        });
    }

    private WebElement matchingSuggestion(String codeInSuggestion) {
        try {
            WebElement smallestMatch = null;
            long smallestArea = Long.MAX_VALUE;
            for (WebElement candidate : airportSuggestions) {
                if (!candidate.isDisplayed()
                        || !candidate.getText().toUpperCase(Locale.ROOT).contains(codeInSuggestion)) {
                    continue;
                }

                long area = (long) candidate.getSize().getWidth() * candidate.getSize().getHeight();
                if (area < smallestArea) {
                    smallestMatch = candidate;
                    smallestArea = area;
                }
            }
            return smallestMatch;
        } catch (StaleElementReferenceException exception) {
            return null;
        }
    }

    public String value(String field) {
        return valueOf("source".equalsIgnoreCase(field) ? sourceField : destinationField);
    }

    public boolean searchEnabled() {
        WebElement button = visible(searchButton);
        return button.isDisplayed() && button.isEnabled();
    }

    public void search() {
        click(searchButton);
    }

    public String url() {
        return driver.getCurrentUrl();
    }

    public String title() {
        return driver.getTitle();
    }
}
