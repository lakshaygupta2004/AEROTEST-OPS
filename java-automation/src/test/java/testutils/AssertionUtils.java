package testutils;
import org.testng.Assert;
public final class AssertionUtils {
    public static void equals(Object actual, Object expected, String message) {
        Assert.assertEquals(actual, expected, message);
    }
    public static void isTrue(boolean actual, String message) {
        Assert.assertTrue(actual, message);
    }
    public static void isFalse(boolean actual, String message) {
        Assert.assertFalse(actual, message);
    }
    public static void notBlank(String value, String message) {
        Assert.assertNotNull(value, message);
        Assert.assertFalse(value.isBlank(), message);
    }
    private AssertionUtils() {
    }
}
