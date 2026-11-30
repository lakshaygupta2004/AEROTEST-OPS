package steps;

import context.TestWorld;
import io.cucumber.java.en.Given;
import org.example.models.FlightSearchData;
import org.example.utils.DatabaseUtils;
import org.example.utils.LogUtils;
import testutils.AssertionUtils;

import java.sql.SQLException;

public final class DatabaseSteps {
    @Given("search data for dataset {string} is entered into the database with trip type {string}, source {string} code {string}, destination {string} code {string}, departure offset {int}, return offset {int}, {int} adults, {int} children, {int} infants, class {string} and fallbacks {string}")
    public void enterSearchData(String datasetKey, String tripType, String sourceCity, String sourceCode, String destinationCity, String destinationCode, int departureOffset, int returnOffset, int adults, int children, int infants, String travelClass, String fallbackClasses) throws SQLException {
        FlightSearchData featureData = new FlightSearchData(datasetKey, tripType, sourceCity, sourceCode, destinationCity, destinationCode, departureOffset, returnOffset, adults, children, infants, travelClass, fallbackClasses);
        TestWorld.get().context.featureSearchData(featureData);
        TestWorld.get().context.addInsertedDatasetKey(datasetKey);
        DatabaseUtils.upsertFlightSearchData(featureData);
        LogUtils.get(getClass()).info("Entered Feature search data for dataset {}", datasetKey);
    }

    @Given("database search data for dataset {string} is retrieved and verified against the Feature values")
    public void retrieveAndVerifySearchData(String datasetKey) throws SQLException {
        FlightSearchData expected = TestWorld.get().context.featureSearchData();
        if (expected == null) {
            throw new IllegalStateException("Feature search data must be entered before database retrieval");
        }
        AssertionUtils.equals(expected.datasetKey(), datasetKey, "Feature dataset does not match the requested dataset");
        FlightSearchData retrieved = DatabaseUtils.retrieveFlightSearchData(datasetKey);
        AssertionUtils.equals(retrieved.datasetKey(), expected.datasetKey(), "Database dataset key differs from Feature");
        AssertionUtils.equals(retrieved.tripType(), expected.tripType(), "Database trip type differs from Feature");
        AssertionUtils.equals(retrieved.sourceCity(), expected.sourceCity(), "Database source city differs from Feature");
        AssertionUtils.equals(retrieved.sourceCode(), expected.sourceCode(), "Database source code differs from Feature");
        AssertionUtils.equals(retrieved.destinationCity(), expected.destinationCity(), "Database destination city differs from Feature");
        AssertionUtils.equals(retrieved.destinationCode(), expected.destinationCode(), "Database destination code differs from Feature");
        AssertionUtils.equals(retrieved.departureOffset(), expected.departureOffset(), "Database departure offset differs from Feature");
        AssertionUtils.equals(retrieved.returnOffset(), expected.returnOffset(), "Database return offset differs from Feature");
        AssertionUtils.equals(retrieved.adults(), expected.adults(), "Database adult count differs from Feature");
        AssertionUtils.equals(retrieved.children(), expected.children(), "Database child count differs from Feature");
        AssertionUtils.equals(retrieved.infants(), expected.infants(), "Database infant count differs from Feature");
        AssertionUtils.equals(retrieved.travelClass(), expected.travelClass(), "Database travel class differs from Feature");
        AssertionUtils.equals(retrieved.fallbackClasses(), expected.fallbackClasses(), "Database fallback classes differ from Feature");
        TestWorld.get().context.databaseSearchData(retrieved);
        LogUtils.get(getClass()).info("Retrieved and verified all search values for dataset {}", datasetKey);
    }
}
