package org.example.utils;
import org.example.models.FlightSearchData;
import java.sql.*;
public final class DatabaseUtils {
    private static String password() {
        String p = System.getProperty("database.password");
        if (p != null && !p.isBlank()) return p;
        p = System.getenv("MYSQL_PASSWORD");
        return p == null ? ConfigReader.get("database.password") : p;
    }
    private static Connection admin() throws SQLException {
        return DriverManager.getConnection(ConfigReader.get("database.admin.url"), ConfigReader.get("database.user"), password());
    }
    private static Connection db() throws SQLException {
        return DriverManager.getConnection(ConfigReader.get("database.url"), ConfigReader.get("database.user"), password());
    }
    public static void ensureFlightSearchDataReady() throws SQLException {
        try (Connection c = admin(); PreparedStatement s = c.prepareStatement(
                "CREATE DATABASE IF NOT EXISTS irctc_flight CHARACTER SET utf8mb4")) {
            s.executeUpdate();
        }
        try (Connection c = db(); PreparedStatement s = c.prepareStatement(
                "CREATE TABLE IF NOT EXISTS flight_search_data ("
                    + "dataset_key VARCHAR(100) PRIMARY KEY,"
                    + "trip_type VARCHAR(30) NOT NULL,"
                    + "source_city VARCHAR(100) NOT NULL,"
                    + "source_code VARCHAR(10) NOT NULL,"
                    + "destination_city VARCHAR(100) NOT NULL,"
                    + "destination_code VARCHAR(10) NOT NULL,"
                    + "departure_offset INT NOT NULL,"
                    + "return_offset INT NOT NULL,"
                    + "adults INT NOT NULL,"
                    + "children INT NOT NULL,"
                    + "infants INT NOT NULL,"
                    + "travel_class VARCHAR(50) NOT NULL,"
                    + "fallback_classes VARCHAR(200),"
                    + "created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,"
                    + "updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP"
                    + ")")) {
            s.executeUpdate();
        }
    }
    public static void upsertFlightSearchData(FlightSearchData data) throws SQLException {
        String sql = "INSERT INTO flight_search_data (dataset_key, trip_type, source_city, source_code, "
                + "destination_city, destination_code, departure_offset, return_offset, adults, children, "
                + "infants, travel_class, fallback_classes) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
                + "ON DUPLICATE KEY UPDATE trip_type=VALUES(trip_type), source_city=VALUES(source_city), "
                + "source_code=VALUES(source_code), destination_city=VALUES(destination_city), "
                + "destination_code=VALUES(destination_code), departure_offset=VALUES(departure_offset), "
                + "return_offset=VALUES(return_offset), adults=VALUES(adults), children=VALUES(children), "
                + "infants=VALUES(infants), travel_class=VALUES(travel_class), fallback_classes=VALUES(fallback_classes)";
        try (Connection c = db(); PreparedStatement statement = c.prepareStatement(sql)) {
            statement.setString(1, data.datasetKey());
            statement.setString(2, data.tripType());
            statement.setString(3, data.sourceCity());
            statement.setString(4, data.sourceCode());
            statement.setString(5, data.destinationCity());
            statement.setString(6, data.destinationCode());
            statement.setInt(7, data.departureOffset());
            statement.setInt(8, data.returnOffset());
            statement.setInt(9, data.adults());
            statement.setInt(10, data.children());
            statement.setInt(11, data.infants());
            statement.setString(12, data.travelClass());
            statement.setString(13, data.fallbackClasses());
            statement.executeUpdate();
        }
    }
    public static FlightSearchData retrieveFlightSearchData(String datasetKey) throws SQLException {
        String sql = "SELECT dataset_key, trip_type, source_city, source_code, destination_city, destination_code, "
                + "departure_offset, return_offset, adults, children, infants, travel_class, fallback_classes "
                + "FROM flight_search_data WHERE dataset_key = ?";
        try (Connection c = db(); PreparedStatement statement = c.prepareStatement(sql)) {
            statement.setString(1, datasetKey);
            try (ResultSet result = statement.executeQuery()) {
                if (result.next()) {
                    return new FlightSearchData(
                            result.getString("dataset_key"), result.getString("trip_type"),
                            result.getString("source_city"), result.getString("source_code"),
                            result.getString("destination_city"), result.getString("destination_code"),
                            result.getInt("departure_offset"), result.getInt("return_offset"),
                            result.getInt("adults"), result.getInt("children"), result.getInt("infants"),
                            result.getString("travel_class"), result.getString("fallback_classes"));
                }
            }
        }
        throw new SQLException("No flight search data found for dataset " + datasetKey);
    }
    public static void deleteFlightSearchData(String datasetKey) throws SQLException {
        try (Connection c = db(); PreparedStatement statement = c.prepareStatement(
                "DELETE FROM flight_search_data WHERE dataset_key = ?")) {
            statement.setString(1, datasetKey);
            statement.executeUpdate();
        }
    }
    private DatabaseUtils() {
    }
}
