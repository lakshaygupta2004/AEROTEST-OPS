package org.example.utils;
import org.openqa.selenium.*;
import java.io.*;
import java.nio.file.*;
import java.time.*;
import java.time.format.*;
public final class ScreenshotUtil {
    public static File capture(String scenarioName, String stage) throws IOException {
        String safeScenarioName = scenarioName.replaceAll("[^A-Za-z0-9_-]", "_");
        String safe = stage.replaceAll("[^A-Za-z0-9_-]", "_");
        String stamp = LocalDateTime.now().format(DateTimeFormatter.ofPattern("yyyyMMdd_HHmmss_SSS"));
        Path dir = Path.of(ConfigReader.get("screenshot.path"));
        Files.createDirectories(dir);
        Path out = dir.resolve(safeScenarioName + "_" + safe + "_" + stamp + "_THREAD_" + Thread.currentThread().threadId() + ".png");
        Files.copy(((TakesScreenshot) DriverFactory.get()).getScreenshotAs(OutputType.FILE).toPath(), out, StandardCopyOption.REPLACE_EXISTING);
        return out.toFile();
    }
    private ScreenshotUtil() {
    }
}
