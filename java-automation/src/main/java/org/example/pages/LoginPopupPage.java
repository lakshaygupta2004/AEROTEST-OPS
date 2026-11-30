package org.example.pages;

import org.openqa.selenium.StaleElementReferenceException;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.WebElement;
import org.openqa.selenium.support.FindBy;

import java.util.List;
import java.util.Locale;

public final class LoginPopupPage extends BasePage {
    @FindBy(css = "[role='dialog'], .modal.show, [class*='login-popup']")
    private List<WebElement> popupCandidates;

    @FindBy(css = "[role='dialog'] button.close, [role='dialog'] [aria-label='Close'], "
            + "[role='dialog'] [class*='close'], .modal.show button.close, "
            + ".modal.show [aria-label='Close'], .modal.show [class*='close'], "
            + "[class*='login-popup'] button.close, [class*='login-popup'] [aria-label='Close'], "
            + "[class*='login-popup'] [class*='close']")
    private List<WebElement> closeButtons;

    public LoginPopupPage(WebDriver driver) {
        super(driver);
    }

    public boolean displayed() {
        try {
            return visiblePopup().isDisplayed();
        } catch (org.openqa.selenium.TimeoutException exception) {
            return false;
        }
    }

    public boolean displayedNow() {
        try {
            return popupCandidates.stream().anyMatch(this::displayedSafely);
        } catch (StaleElementReferenceException exception) {
            return false;
        }
    }

    public boolean hasRequiredControls() {
        String text = visiblePopup().getText().toLowerCase(Locale.ROOT);
        return text.contains("login") && (text.contains("user") || text.contains("guest"));
    }

    public void close() {
        WebElement closeButton = wait.until(driver -> closeButtons.stream()
                .filter(this::displayedSafely)
                .findFirst()
                .orElse(null));
        click(closeButton);
        wait.until(driver -> popupCandidates.stream().noneMatch(this::displayedSafely));
    }

    private WebElement visiblePopup() {
        return wait.until(driver -> popupCandidates.stream()
                .filter(this::displayedSafely)
                .findFirst()
                .orElse(null));
    }

    private boolean displayedSafely(WebElement element) {
        try {
            return element.isDisplayed();
        } catch (StaleElementReferenceException exception) {
            return false;
        }
    }
}
