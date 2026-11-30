package org.example.pages;
import org.example.utils.*;
import org.openqa.selenium.*;
import java.time.*;
import java.time.format.TextStyle;
import java.util.Locale;
public final class CalendarPage {
    private final WebDriver d;
    private final WaitUtils w;
    public CalendarPage(WebDriver d) {
        this.d = d;
        w = new WaitUtils(d);
    }
    private String picker(String fieldId) {
        return "//*[@id='" + fieldId + "']/ancestor::div[contains(@class,'date-wrapper')]//div[contains(@class,'datepicker')]";
    }
    private By day(String fieldId, LocalDate date) {
        return By.xpath(picker(fieldId) + "//div[contains(@class,'datepicker-days')]//span[normalize-space(text()[1])='" + date.getDayOfMonth() + "' and contains(concat(' ',normalize-space(@class),' '),' act ')]");
    }
    private By activeMonth(String fieldId, LocalDate date) {
        String month = date.getMonth().getDisplayName(TextStyle.FULL, Locale.ENGLISH);
        return By.xpath(picker(fieldId) + "//div[contains(@class,'date-table-right')]//tr[contains(@class,'active') and .//sub[normalize-space()='" + date.getYear() + "'] and .//span[normalize-space()='" + month + "']]");
    }
    private void open(String fieldId) {
        w.clickable(By.id(fieldId)).click();
    }
    private void showMonth(String fieldId, LocalDate date) {
        String month = date.getMonth().getDisplayName(TextStyle.FULL, Locale.ENGLISH);
        String year = Integer.toString(date.getYear());
        if (!d.findElements(activeMonth(fieldId, date)).stream().anyMatch(WebElement::isDisplayed)) {
            By targetMonth = By.xpath(picker(fieldId) + "//div[contains(@class,'date-table-right')]//tr[.//sub[normalize-space()='" + year + "'] and .//span[contains(@class,'ML-Month') and normalize-space()='" + month + "']]");
            w.clickable(targetMonth).click();
        }
    }
    private void select(String fieldId, LocalDate date) {
        open(fieldId);
        showMonth(fieldId, date);
        if (d.findElements(activeMonth(fieldId, date)).stream().noneMatch(WebElement::isDisplayed)) {
            throw new NoSuchElementException("Calendar did not open the requested month for " + date);
        }
        WebElement dateCell = w.clickable(day(fieldId, date));
        ((JavascriptExecutor) d).executeScript("arguments[0].click();", dateCell);
    }
    public void selectDeparture(LocalDate d) {
        select("originDate", d);
    }
    public void selectReturn(LocalDate d) {
        select("returnDate", d);
    }
    public boolean isDateEnabled(LocalDate date) {
        String fieldId = "returnDate";
        open(fieldId);
        showMonth(fieldId, date);
        if (d.findElements(activeMonth(fieldId, date)).stream().noneMatch(WebElement::isDisplayed)) return false;
        return d.findElements(day(fieldId, date)).stream().anyMatch(e -> e.isDisplayed() && e.isEnabled());
    }
    public String selectedDate(String fieldId) {
        return w.visible(By.id(fieldId)).getAttribute("value");
    }
}
