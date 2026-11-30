package org.example.utils;
import io.github.bonigarcia.wdm.WebDriverManager;
import org.openqa.selenium.*;
import org.openqa.selenium.chrome.*;
import org.openqa.selenium.edge.*;
import java.time.Duration;
public final class DriverFactory {
    private static final ThreadLocal<WebDriver> DRIVER = new ThreadLocal<>();
    public static void start(String browser) {
        if (DRIVER.get() != null) throw new IllegalStateException("Driver already started");
        WebDriver d;
        if ("edge".equalsIgnoreCase(browser)) {
            d = new EdgeDriver();
        } else {
            WebDriverManager.chromedriver().setup();
            d = new ChromeDriver();
        }
        d.manage().window().setSize(new Dimension(1600, 1000));
        d.manage().timeouts().implicitlyWait(Duration.ofSeconds(Long.parseLong(ConfigReader.get("implicit.wait.seconds"))));
        DRIVER.set(d);
    }
    public static WebDriver get() {
        WebDriver d = DRIVER.get();
        if (d == null) throw new IllegalStateException("Driver not initialized");
        return d;
    }
    public static void stop() {
        WebDriver d = DRIVER.get();
        try {
            if (d != null) d.quit();
        } finally {
            DRIVER.remove();
        }
    }
    private DriverFactory() {
    }
}
