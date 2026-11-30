package org.example.pages;

import org.example.utils.ConfigReader;
import org.openqa.selenium.JavascriptExecutor;
import org.openqa.selenium.NoSuchElementException;
import org.openqa.selenium.StaleElementReferenceException;
import org.openqa.selenium.WebDriver;
import org.openqa.selenium.WebElement;
import org.openqa.selenium.support.PageFactory;
import org.openqa.selenium.support.ui.ExpectedConditions;
import org.openqa.selenium.support.ui.WebDriverWait;

import java.time.Duration;

public abstract class BasePage {
    protected final WebDriver driver;
    protected final WebDriverWait wait;

    protected BasePage(WebDriver driver) {
        this.driver = driver;
        this.wait = new WebDriverWait(driver,
                Duration.ofSeconds(Long.parseLong(ConfigReader.get("explicit.wait.seconds"))));
        PageFactory.initElements(driver, this);
    }

    protected WebElement visible(WebElement element) {
        return wait.until(ExpectedConditions.visibilityOf(element));
    }

    protected WebElement clickable(WebElement element) {
        return wait.until(ExpectedConditions.elementToBeClickable(element));
    }

    protected void click(WebElement element) {
        clickable(element).click();
    }

    protected void type(WebElement element, String value) {
        WebElement input = visible(element);
        input.clear();
        input.sendKeys(value);
    }

    protected void javaScriptClick(WebElement element) {
        WebElement availableElement = wait.until(driver -> {
            try {
                return element.isEnabled() ? element : null;
            } catch (NoSuchElementException | StaleElementReferenceException exception) {
                return null;
            }
        });
        ((JavascriptExecutor) driver).executeScript("arguments[0].click();", availableElement);
    }

    protected String valueOf(WebElement element) {
        String value = visible(element).getAttribute("value");
        return value == null ? "" : value.trim();
    }
}
