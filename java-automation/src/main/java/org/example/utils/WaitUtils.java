package org.example.utils;
import org.openqa.selenium.*;
import org.openqa.selenium.support.ui.*;
import java.time.Duration;
import java.util.List;
public final class WaitUtils {
    private final WebDriver d;
    private final WebDriverWait w;
    public WaitUtils(WebDriver d) {
        this.d = d;
        this.w = new WebDriverWait(d, Duration.ofSeconds(Long.parseLong(ConfigReader.get("explicit.wait.seconds"))));
    }
    public WebElement visible(By by) {
        return w.until(driver -> driver.findElements(by).stream()
                .filter(WebElement::isDisplayed)
                .findFirst()
                .orElse(null));
    }
    public WebElement clickable(By by) {
        return w.until(driver -> driver.findElements(by).stream()
                .filter(WebElement::isDisplayed)
                .filter(WebElement::isEnabled)
                .findFirst()
                .orElse(null));
    }
    public WebElement clickable(WebElement parent, By by) {
        return w.until(driver -> parent.findElements(by).stream()
                .filter(WebElement::isDisplayed)
                .filter(WebElement::isEnabled)
                .findFirst()
                .orElse(null));
    }
    public List<WebElement> allVisible(By by) {
        return w.until(ExpectedConditions.visibilityOfAllElementsLocatedBy(by));
    }
    public boolean invisible(By by) {
        return w.until(ExpectedConditions.invisibilityOfElementLocated(by));
    }
    public boolean urlContains(String value) {
        return w.until(ExpectedConditions.urlContains(value));
    }
    public void stale(WebElement e) {
        w.until(ExpectedConditions.stalenessOf(e));
    }
    public List<WebElement> countMoreThan(By by, int n) {
        return w.until(x -> {
            List<WebElement> a = x.findElements(by);
            return a.size() > n ? a : null;
        });
    }
}
