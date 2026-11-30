package context;

import org.example.pages.CalendarPage;
import org.example.pages.FareSelectionPage;
import org.example.pages.FlightFilterPage;
import org.example.pages.HomePage;
import org.example.pages.LoginPopupPage;
import org.example.pages.ResultPage;
import org.example.pages.TravellerClassPage;
import org.example.utils.ConfigReader;
import org.example.utils.DriverFactory;
import org.openqa.selenium.WebDriver;

public final class TestWorld {
    private static final ThreadLocal<TestWorld> CURRENT = ThreadLocal.withInitial(TestWorld::new);
    public WebDriver driver;
    public HomePage home;
    public CalendarPage calendar;
    public TravellerClassPage traveller;
    public ResultPage result;
    public FlightFilterPage filter;
    public FareSelectionPage fareSelection;
    public LoginPopupPage loginPopup;
    public String browser;
    public final ScenarioContext context = new ScenarioContext();

    public static TestWorld get() {
        return CURRENT.get();
    }

    public void start() {
        browser = System.getProperty("browser", ConfigReader.get("browser"));
        DriverFactory.start(browser);
        driver = DriverFactory.get();
        home = new HomePage(driver);
        calendar = new CalendarPage(driver);
        traveller = new TravellerClassPage(driver);
        result = new ResultPage(driver);
        filter = new FlightFilterPage(driver);
        fareSelection = new FareSelectionPage(driver);
        loginPopup = new LoginPopupPage(driver);
    }

    public void stop() {
        try {
            DriverFactory.stop();
        } finally {
            context.clear();
            CURRENT.remove();
        }
    }
}
