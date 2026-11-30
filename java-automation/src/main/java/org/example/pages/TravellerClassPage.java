package org.example.pages;
import org.example.utils.*;
import org.openqa.selenium.*;
import org.openqa.selenium.support.ui.Select;
import java.util.*;
public final class TravellerClassPage {
    private final WebDriver d;
    private final WaitUtils w;
    public TravellerClassPage(WebDriver d) {
        this.d = d;
        w = new WaitUtils(d);
    }
    public void open() {
        WebElement control = w.clickable(By.id("noOfpaxEtc"));
        if (!isOpen()) {
            ((JavascriptExecutor) d).executeScript("arguments[0].click();", control);
            w.visible(By.id("travelClass"));
        }
    }
    private boolean isOpen() {
        return d.findElements(By.id("travelClass")).stream().anyMatch(WebElement::isDisplayed);
    }
    private void close() {
        WebElement control = w.clickable(By.id("noOfpaxEtc"));
        if ("true".equals(control.getAttribute("aria-expanded"))) control.click();
    }
    private void setCount(String label, int target) {
        if (target < 0 || ("Adult".equals(label) && target < 1)) {
            throw new IllegalArgumentException("Invalid " + label.toLowerCase(Locale.ROOT) + " count: " + target);
        }
        String group = "//div[contains(@class,'room_guest-wrap-in')][.//span[normalize-space()='" + label + "']]";
        By value = By.xpath(group + "//div[contains(@class,'years-wrap')]/span");
        By increment = By.xpath(group + "//div[contains(@class,'years-wrap')]/a[2]");
        By decrement = By.xpath(group + "//div[contains(@class,'years-wrap')]/a[1]");
        boolean counterDisplayed = d.findElements(value).stream().anyMatch(WebElement::isDisplayed);
        if (!counterDisplayed && target == 0 && !"Adult".equals(label)) {
            return;
        }
        w.visible(value);
        int guard = 0;
        while (read(value) != target && guard++ < 10) {
            int current = read(value);
            WebElement button = w.clickable(current < target ? increment : decrement);
            ((JavascriptExecutor) d).executeScript("arguments[0].click();", button);
            new org.openqa.selenium.support.ui.WebDriverWait(d,
                    java.time.Duration.ofSeconds(Long.parseLong(ConfigReader.get("explicit.wait.seconds"))))
                    .until(driver -> read(value) != current);
        }
        if (read(value) != target) {
            throw new IllegalStateException("Could not set " + label.toLowerCase(Locale.ROOT) + " count to " + target);
        }
    }
    private int read(By b) {
        String x = w.visible(b).getText().replaceAll("\\D", "");
        return x.isBlank() ? 0 : Integer.parseInt(x);
    }
    public void setTravellers(int adults, int children, int infants) {
        open();
        setCount("Adult", adults);
        setCount("Child", children);
        setCount("Infant", infants);
        close();
    }
    public String selectClass(String preferred, String fallbacks) {
        open();
        Select select = new Select(w.visible(By.id("travelClass")));
        List<String> values = new ArrayList<>();
        if (preferred != null && !preferred.isBlank()) values.add(preferred);
        if (fallbacks != null) values.addAll(Arrays.asList(fallbacks.split(",")));
        for (String value : values) {
            String requested = normalize(value);
            for (WebElement option : select.getOptions()) {
                String label = option.getText().trim();
                if (normalize(label).equals(requested)) {
                    select.selectByVisibleText(label);
                    close();
                    return label;
                }
            }
        }
        throw new org.openqa.selenium.NoSuchElementException("No configured class available");
    }
    public int displayedTotal() {
        WebElement summary = w.visible(By.id("noOfpaxEtc"));
        String text = summary.getAttribute("value");
        if (text == null || text.isBlank()) text = summary.getAttribute("placeholder");
        String x = text == null ? "" : text.replaceFirst("^\\D*(\\d+).*$", "$1");
        return x.isBlank() ? 0 : Integer.parseInt(x);
    }
    private String normalize(String value) {
        return value == null ? "" : value.replaceAll("[^a-zA-Z]", "").toLowerCase(Locale.ROOT);
    }
}
