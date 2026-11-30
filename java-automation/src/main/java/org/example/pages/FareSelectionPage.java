package org.example.pages;
import org.example.models.*;
import org.example.utils.*;
import org.openqa.selenium.*;
import java.util.*;
public final class FareSelectionPage {
    private final WebDriver d;
    private final WaitUtils w;
    private final By cards = By.cssSelector(".cardFare, [data-testid*='fare']");
    private final By unavailableMessage = By.xpath("//*[contains(translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'FLIGHT SELECTED BY YOU IS NOT AVAILABLE')]");
    public FareSelectionPage(WebDriver d) {
        this.d = d;
        w = new WaitUtils(d);
    }
    public void openFor(WebElement flightCard) {
        By viewPrices = By.xpath(".//*[self::button or self::a or @role='button'][contains(translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'VIEW PRICES')]");
        WebElement button = w.clickable(flightCard, viewPrices);
        ((JavascriptExecutor) d).executeScript("arguments[0].click();", button);
        w.countMoreThan(cards, 0);
    }
    public void openRoundTripFareOptions() {
        By bookButton = By.xpath("//*[self::button or self::a or @role='button'][translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ')='BOOK']");
        w.clickable(bookButton).click();
        w.countMoreThan(cards, 0);
    }
    public List<FareDetails> fares() {
        List<WebElement> x = w.allVisible(cards);
        List<FareDetails> out = new ArrayList<>();
        for (int i = 0; i < x.size(); i++) {
            String t = x.get(i).getText();
            String[] l = t.split("\\R");
            double p = PriceUtils.parse(t);
            String name = Arrays.stream(l).map(String::trim).filter(line -> !line.isBlank())
                    .filter(line -> !line.contains("â‚¹") && !line.matches("\\d+ Adult.*"))
                    .findFirst().orElse("");
            out.add(new FareDetails(name, p, "", "", "", "", "", i));
        }
        return out;
    }
    public boolean fareOptionsDisplayed() {
        return d.findElements(cards).stream().anyMatch(WebElement::isDisplayed);
    }
    public FareDetails select(String strategy) {
        List<FareDetails> x = fares();
        if (x.isEmpty()) throw new org.openqa.selenium.NoSuchElementException("No fares");
        if ("LOWEST_PRICE".equalsIgnoreCase(strategy)) {
            return x.stream().min(Comparator.comparingDouble(FareDetails::farePrice)).orElseThrow();
        }
        if ("FIRST_AVAILABLE".equalsIgnoreCase(strategy)) return x.get(0);
        throw new IllegalArgumentException("Unsupported fare strategy: " + strategy);
    }
    public void book(FareDetails fare) {
        WebElement card = w.allVisible(cards).get(fare.cardIndex());
        List<WebElement> bookButtons = card.findElements(By.xpath(".//*[contains(translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ'),'BOOK NOW')]"));
        if (!bookButtons.isEmpty() && bookButtons.get(0).isDisplayed() && bookButtons.get(0).isEnabled()) {
            bookButtons.get(0).click();
            return;
        }
        if (!d.getCurrentUrl().toLowerCase(Locale.ROOT).contains("/roundtrip?")) {
            throw new org.openqa.selenium.NoSuchElementException("No enabled Book Now button found for selected fare");
        }
        List<WebElement> selectionControls = card.findElements(By.cssSelector("input[type='radio'], [role='radio']"));
        if (selectionControls.isEmpty()) {
            card.click();
        } else if (!selectionControls.get(0).isSelected()) {
            selectionControls.get(0).click();
        }
        By continueButton = By.xpath("//*[self::button or self::a or @role='button'][translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ')='CONTINUE']");
        w.clickable(continueButton).click();
        WebElement selectedCard = w.allVisible(cards).get(fare.cardIndex());
        By finalBookButton = By.xpath(".//*[self::button or self::a or @role='button'][translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ')='BOOK NOW']");
        List<WebElement> finalBookButtons = selectedCard.findElements(finalBookButton);
        if (!finalBookButtons.isEmpty() && finalBookButtons.get(0).isDisplayed() && finalBookButtons.get(0).isEnabled()) {
            finalBookButtons.get(0).click();
        } else {
            By pageBookButton = By.xpath("//*[self::button or self::a or @role='button'][translate(normalize-space(.),'abcdefghijklmnopqrstuvwxyz','ABCDEFGHIJKLMNOPQRSTUVWXYZ')='BOOK NOW']");
            w.clickable(pageBookButton).click();
        }
    }
    public boolean bookingUnavailable() {
        return d.findElements(unavailableMessage).stream().anyMatch(WebElement::isDisplayed);
    }
    public void dismissBookingUnavailable() {
        By okButton = By.xpath("//*[self::button or @role='button'][normalize-space(.)='Ok' or normalize-space(.)='OK']");
        w.clickable(okButton).click();
        new org.openqa.selenium.support.ui.WebDriverWait(d,
                java.time.Duration.ofSeconds(Long.parseLong(ConfigReader.get("explicit.wait.seconds"))))
                .until(driver -> !bookingUnavailable());
    }
}
