package hooks;

import context.TestWorld;
import io.cucumber.java.After;
import io.cucumber.java.AfterStep;
import io.cucumber.java.Before;
import io.cucumber.java.Scenario;
import org.example.utils.DatabaseUtils;
import org.example.utils.LogUtils;
import org.example.utils.ScreenshotUtil;

import java.io.File;
import java.io.IOException;
import java.nio.file.Files;
import java.sql.SQLException;

public final class CucumberHooks {
    @Before(order = 0)
    public void start(Scenario scenario) {
        TestWorld.get().start();
        TestWorld.get().context.scenarioName(scenario.getName());
        LogUtils.get(getClass()).info("SCENARIO STARTED: {}", scenario.getName());
    }

    @Before(value = "@database", order = 10)
    public void ensureDatabaseReady() throws SQLException {
        DatabaseUtils.ensureFlightSearchDataReady();
    }

    @AfterStep
    public void attachFailedStepScreenshot(Scenario scenario) throws IOException {
        if (scenario.isFailed()) {
            attachScreenshot(scenario, "FAILED_STEP");
        }
    }

    @After(value = "@database", order = 100)
    public void cleanDatabaseDatasets() throws SQLException {
        if (Boolean.parseBoolean(System.getProperty("keep.database.data", "false"))) return;
        for (String datasetKey : TestWorld.get().context.insertedDatasetKeys()) {
            DatabaseUtils.deleteFlightSearchData(datasetKey);
            LogUtils.get(getClass()).info("Deleted database dataset {}", datasetKey);
        }
    }

    @After(order = 0)
    public void stop(Scenario scenario) {
        try {
            LogUtils.get(getClass()).info("SCENARIO {}: {}", scenario.getStatus(), scenario.getName());
        } finally {
            TestWorld.get().stop();
        }
    }

    private void attachScreenshot(Scenario scenario, String stage) throws IOException {
        File screenshot = ScreenshotUtil.capture(scenario.getName(), stage);
        TestWorld.get().context.screenshot(screenshot);
        scenario.attach(Files.readAllBytes(screenshot.toPath()), "image/png", stage);
    }
}
