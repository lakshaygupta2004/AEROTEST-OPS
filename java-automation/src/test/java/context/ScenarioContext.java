package context;

import org.example.models.FareDetails;
import org.example.models.FlightDetails;
import org.example.models.FlightSearchData;
import org.openqa.selenium.WebElement;

import java.io.File;
import java.util.ArrayList;
import java.util.List;

public final class ScenarioContext {
    private String scenarioName;
    private String tripType;
    private String sourceCity;
    private String sourceCode;
    private String destinationCity;
    private String destinationCode;
    private int departureOffset;
    private int returnOffset;
    private int invalidReturnOffset;
    private int sameDayReturnOffset;
    private int adults;
    private int children;
    private int infants;
    private String preferredClass;
    private String fallbackClasses;
    private String fareStrategy;
    private String expectedStatus;
    private final List<Integer> alternateDepartureOffsets = new ArrayList<>();
    private WebElement selectedFlightCard;
    private FlightDetails selectedFlight;
    private FareDetails selectedFare;
    private File screenshot;
    private boolean sameDayBoundaryChecked;
    private boolean sameDayReturnEnabled;
    private String validationOutcome;
    private FlightSearchData featureSearchData;
    private FlightSearchData databaseSearchData;
    private final List<String> insertedDatasetKeys = new ArrayList<>();

    public void clear() {
        scenarioName = tripType = sourceCity = sourceCode = destinationCity = destinationCode = null;
        preferredClass = fallbackClasses = fareStrategy = expectedStatus = null;
        departureOffset = returnOffset = invalidReturnOffset = sameDayReturnOffset = 0;
        adults = children = infants = 0;
        alternateDepartureOffsets.clear();
        selectedFlightCard = null;
        selectedFlight = null;
        selectedFare = null;
        screenshot = null;
        sameDayBoundaryChecked = false;
        sameDayReturnEnabled = false;
        validationOutcome = null;
        featureSearchData = null;
        databaseSearchData = null;
        insertedDatasetKeys.clear();
    }

    public String scenarioName() {
        return scenarioName;
    }

    public void scenarioName(String value) {
        scenarioName = value;
    }

    public String tripType() {
        return tripType;
    }

    public void tripType(String value) {
        tripType = value;
    }

    public String sourceCity() {
        return sourceCity;
    }

    public void sourceCity(String value) {
        sourceCity = value;
    }

    public String sourceCode() {
        return sourceCode;
    }

    public void sourceCode(String value) {
        sourceCode = value;
    }

    public String destinationCity() {
        return destinationCity;
    }

    public void destinationCity(String value) {
        destinationCity = value;
    }

    public String destinationCode() {
        return destinationCode;
    }

    public void destinationCode(String value) {
        destinationCode = value;
    }

    public int departureOffset() {
        return departureOffset;
    }

    public void departureOffset(int value) {
        departureOffset = value;
    }

    public int returnOffset() {
        return returnOffset;
    }

    public void returnOffset(int value) {
        returnOffset = value;
    }

    public int invalidReturnOffset() {
        return invalidReturnOffset;
    }

    public void invalidReturnOffset(int value) {
        invalidReturnOffset = value;
    }

    public int sameDayReturnOffset() {
        return sameDayReturnOffset;
    }

    public void sameDayReturnOffset(int value) {
        sameDayReturnOffset = value;
    }

    public int adults() {
        return adults;
    }

    public void adults(int value) {
        adults = value;
    }

    public int children() {
        return children;
    }

    public void children(int value) {
        children = value;
    }

    public int infants() {
        return infants;
    }

    public void infants(int value) {
        infants = value;
    }

    public String preferredClass() {
        return preferredClass;
    }

    public void preferredClass(String value) {
        preferredClass = value;
    }

    public String fallbackClasses() {
        return fallbackClasses;
    }

    public void fallbackClasses(String value) {
        fallbackClasses = value;
    }

    public String fareStrategy() {
        return fareStrategy;
    }

    public void fareStrategy(String value) {
        fareStrategy = value;
    }

    public String expectedStatus() {
        return expectedStatus;
    }

    public void expectedStatus(String value) {
        expectedStatus = value;
    }

    public List<Integer> alternateDepartureOffsets() {
        return List.copyOf(alternateDepartureOffsets);
    }

    public void alternateDepartureOffsets(List<Integer> values) {
        alternateDepartureOffsets.clear();
        alternateDepartureOffsets.addAll(values);
    }

    public WebElement selectedFlightCard() {
        return selectedFlightCard;
    }

    public void selectedFlightCard(WebElement value) {
        selectedFlightCard = value;
    }

    public FlightDetails selectedFlight() {
        return selectedFlight;
    }

    public void selectedFlight(FlightDetails value) {
        selectedFlight = value;
    }

    public FareDetails selectedFare() {
        return selectedFare;
    }

    public void selectedFare(FareDetails value) {
        selectedFare = value;
    }

    public File screenshot() {
        return screenshot;
    }

    public void screenshot(File value) {
        screenshot = value;
    }

    public boolean sameDayBoundaryChecked() {
        return sameDayBoundaryChecked;
    }

    public void sameDayBoundaryChecked(boolean value) {
        sameDayBoundaryChecked = value;
    }

    public boolean sameDayReturnEnabled() {
        return sameDayReturnEnabled;
    }

    public void sameDayReturnEnabled(boolean value) {
        sameDayReturnEnabled = value;
    }

    public String validationOutcome() {
        return validationOutcome;
    }

    public void validationOutcome(String value) {
        validationOutcome = value;
    }

    public FlightSearchData featureSearchData() {
        return featureSearchData;
    }

    public void featureSearchData(FlightSearchData value) {
        featureSearchData = value;
    }

    public FlightSearchData databaseSearchData() {
        return databaseSearchData;
    }

    public void databaseSearchData(FlightSearchData value) {
        databaseSearchData = value;
    }

    public void addInsertedDatasetKey(String value) {
        if (!insertedDatasetKeys.contains(value)) insertedDatasetKeys.add(value);
    }

    public List<String> insertedDatasetKeys() {
        return List.copyOf(insertedDatasetKeys);
    }
}
