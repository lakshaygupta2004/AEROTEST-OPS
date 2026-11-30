package org.example.utils;
import java.util.regex.Matcher;
import java.util.regex.Pattern;
public final class PriceUtils {
    private static final Pattern CURRENCY_AMOUNT =
            Pattern.compile("(?:â‚¹|INR|Rs\\.?)[\\s]*([0-9][0-9,]*(?:\\.[0-9]{1,2})?)", Pattern.CASE_INSENSITIVE);
    private static final Pattern NUMBER = Pattern.compile("[0-9][0-9,]*(?:\\.[0-9]{1,2})?");
    public static double parse(String text) {
        Matcher currencyMatcher = CURRENCY_AMOUNT.matcher(text);
        if (currencyMatcher.find()) {
            return Double.parseDouble(currencyMatcher.group(1).replace(",", ""));
        }
        Matcher numberMatcher = NUMBER.matcher(text);
        if (!numberMatcher.find()) throw new IllegalArgumentException("No price in: " + text);
        return Double.parseDouble(numberMatcher.group().replace(",", ""));
    }
    private PriceUtils() {
    }
}
