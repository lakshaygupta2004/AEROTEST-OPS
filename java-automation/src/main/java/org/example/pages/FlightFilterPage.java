package org.example.pages;
import org.example.utils.*;
import org.openqa.selenium.*;
import java.time.Duration;
import java.util.*;
public final class FlightFilterPage {
    private final WebDriver d;
    private final WaitUtils w;
    private boolean nextSortAscending = true;
    public FlightFilterPage(WebDriver d) {
        this.d = d;
        w = new WaitUtils(d);
    }
    public List<Double> prices() {
        return d.findElements(By.cssSelector("div.right-searchbarbtm")).stream()
                .filter(WebElement::isDisplayed)
                .map(x -> {
            try {
                return PriceUtils.parse(x.getText());
            } catch (Exception e) {
                return 0d;
            }
        }).filter(x -> x > 0).toList();
    }
    public String selectFirstAvailableAirline() {
        By optionLocator = By.xpath("//div[contains(@class,'heading-filter') and normalize-space()='Airlines']/following-sibling::div[contains(@class,'heading-filterin')][1]//div[contains(@class,'search-option-bar')][.//input[@type='checkbox']]");
        List<WebElement> options = d.findElements(optionLocator).stream()
                .filter(WebElement::isDisplayed)
                .toList();
        if (options.isEmpty()) return "";
        WebElement option = options.get(0);
        String airline = option.getText().trim();
        WebElement checkbox = w.clickable(option, By.cssSelector("input[type='checkbox']"));
        if (!checkbox.isSelected()) {
            ((JavascriptExecutor) d).executeScript("arguments[0].click();", checkbox);
        }
        if (!checkbox.isSelected()) throw new WebDriverException("Could not select airline filter: " + airline);
        return airline;
    }
    public void sortPrice() {
        List<Double> currentPrices = prices();
        if (!isSorted(currentPrices, nextSortAscending)) {
            By priceHeader = By.xpath("//div[contains(@class,'right-searchbar')]//*[normalize-space(text())='Price']");
            w.clickable(priceHeader).click();
            new org.openqa.selenium.support.ui.WebDriverWait(d, Duration.ofSeconds(
                    Long.parseLong(ConfigReader.get("explicit.wait.seconds"))))
                    .until(driver -> isSorted(prices(), nextSortAscending));
        }
        nextSortAscending = !nextSortAscending;
    }
    public boolean ascending(List<Double> x) {
        for (int i = 1; i < x.size(); i++) if (x.get(i) < x.get(i - 1)) return false;
        return true;
    }
    public boolean descending(List<Double> x) {
        for (int i = 1; i < x.size(); i++) if (x.get(i) > x.get(i - 1)) return false;
        return true;
    }
    private boolean isSorted(List<Double> values, boolean ascending) {
        if (values.isEmpty()) return false;
        return ascending ? ascending(values) : descending(values);
    }
    public void clearFilters() {
        List<WebElement> x = d.findElements(By.xpath("//*[contains(translate(.,'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'CLEAR')]"));
        if (!x.isEmpty()) x.get(0).click();
    }
}
