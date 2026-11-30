import java.io.*;
import java.net.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.sql.*;
import java.util.*;

/** Private stdin/stdout bridge for the opt-in Python verification adapter. */
class MysqlEvidenceVerification {
    static final String TABLE = "aerotest_evidence_verification";
    static final String COLUMNS = "verification_id,execution_id,run_id,dataset,browser,status,screenshot_path,screenshot_sha256,reviewer";
    static final String CREATE = "CREATE TABLE IF NOT EXISTS " + TABLE + " ("
        + "verification_id VARCHAR(64) CHARACTER SET ascii COLLATE ascii_bin PRIMARY KEY,"
        + "execution_id VARCHAR(100) NOT NULL,run_id VARCHAR(100) NOT NULL,"
        + "dataset VARCHAR(255) NOT NULL,browser VARCHAR(30) NOT NULL,status VARCHAR(20) NOT NULL,"
        + "screenshot_path VARCHAR(1000) NOT NULL,screenshot_sha256 CHAR(64) NOT NULL,"
        + "reviewer VARCHAR(200) NOT NULL,created_at TIMESTAMP(6) NOT NULL DEFAULT CURRENT_TIMESTAMP(6)"
        + ") ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin";
    static final String INSERT = "INSERT INTO " + TABLE + " (" + COLUMNS + ") VALUES (?,?,?,?,?,?,?,?,?)";
    static final String SELECT = "SELECT " + COLUMNS + ",created_at FROM " + TABLE + " WHERE verification_id = ?";

    static String read(BufferedReader input) throws IOException {
        String line = input.readLine();
        if (line == null || line.length() > 32768) throw new IOException();
        return new String(Base64.getDecoder().decode(line), StandardCharsets.UTF_8);
    }

    static String dotenvPassword(Path path, String fallback) throws IOException {
        if (!Files.isRegularFile(path)) return fallback;
        String value = fallback;
        for (String line : Files.readAllLines(path, StandardCharsets.UTF_8)) {
            String s = line.strip();
            if (s.startsWith("export ")) s = s.substring(7).strip();
            int equals = s.indexOf('=');
            if (equals < 0 || !s.substring(0, equals).strip().equals("MYSQL_PASSWORD")) continue;
            String v = s.substring(equals + 1).strip();
            if (v.startsWith("\"") || v.startsWith("'")) {
                char quote = v.charAt(0);
                StringBuilder decoded = new StringBuilder();
                boolean closed = false;
                int i = 1;
                for (; i < v.length(); i++) {
                    char ch = v.charAt(i);
                    if (ch == quote) { closed = true; i++; break; }
                    if (ch == '\\' && i + 1 < v.length()) {
                        char next = v.charAt(i + 1);
                        if (next == quote || next == '\\') { decoded.append(next); i++; continue; }
                        if (quote == '"' && "nrt".indexOf(next) >= 0) {
                            decoded.append(next == 'n' ? '\n' : next == 'r' ? '\r' : '\t'); i++; continue;
                        }
                    }
                    decoded.append(ch);
                }
                String tail = v.substring(i).strip();
                if (!closed || (!tail.isEmpty() && !tail.startsWith("#"))) throw new IOException();
                value = decoded.toString();
            } else {
                int comment = v.indexOf(" #");
                value = comment < 0 ? v : v.substring(0, comment).stripTrailing();
            }
        }
        return value;
    }

    static void verify(Path root, String[] expected) throws Exception {
        Properties config = new Properties();
        try (Reader r = Files.newBufferedReader(root.resolve(Path.of("java-automation", "src", "test", "resources", "config.properties")))) {
            config.load(r);
        }
        String configured = config.getProperty("database.url", "");
        if (!configured.startsWith("jdbc:mysql://")) { System.out.println("ERROR\tCONFIGURATION"); return; }
        URI uri = URI.create(configured.substring(5));
        String host = uri.getHost();
        if (host == null || !Set.of("localhost", "127.0.0.1", "[::1]", "::1").contains(host.toLowerCase(Locale.ROOT)) || uri.getUserInfo() != null) {
            System.out.println("ERROR\tNONLOCAL"); return;
        }
        String schema = uri.getPath();
        if (schema == null || !schema.matches("/[A-Za-z0-9_$-]+") || uri.getFragment() != null || uri.getPort() == 0 || uri.getPort() > 65535) {
            System.out.println("ERROR\tCONFIGURATION"); return;
        }
        String user = config.getProperty("database.user", "");
        if (user.isBlank()) { System.out.println("ERROR\tCONFIGURATION"); return; }
        String password = System.getenv("MYSQL_PASSWORD");
        if (password == null) password = config.getProperty("database.password", "");
        password = dotenvPassword(root.resolve(".env"), password);
        Properties props = new Properties();
        props.setProperty("user", user);
        props.setProperty("password", password);
        props.setProperty("connectTimeout", "5000");
        props.setProperty("socketTimeout", "10000");
        props.setProperty("createDatabaseIfNotExist", "false");
        props.setProperty("allowMultiQueries", "false");
        props.setProperty("allowLoadLocalInfile", "false");
        props.setProperty("characterEncoding", "UTF-8");
        if (uri.getRawQuery() != null) {
            for (String param : uri.getRawQuery().split("&")) {
                String[] pair = param.split("=", 2);
                if (pair.length == 2 && Set.of("useSSL", "requireSSL", "verifyServerCertificate", "sslMode", "allowPublicKeyRetrieval", "serverTimezone").contains(pair[0]))
                    props.setProperty(pair[0], URLDecoder.decode(pair[1], StandardCharsets.UTF_8));
            }
        }
        // Pin localhost to a literal loopback address; do not trust DNS or URL options.
        String address = host.contains(":") ? "[::1]" : "127.0.0.1";
        String url = "jdbc:mysql://" + address + ":" + (uri.getPort() < 0 ? 3306 : uri.getPort()) + schema;
        try (Connection connection = DriverManager.getConnection(url, props);
             Statement statement = connection.createStatement()) {
            statement.setQueryTimeout(10);
            statement.execute(CREATE);
        }
        boolean inserted = false;
        try (Connection connection = DriverManager.getConnection(url, props);
             PreparedStatement statement = connection.prepareStatement(INSERT)) {
            statement.setQueryTimeout(10);
            for (int i = 0; i < expected.length; i++) statement.setString(i + 1, expected[i]);
            try { statement.executeUpdate(); inserted = true; }
            catch (SQLException error) { if (error.getErrorCode() != 1062) throw error; }
        }
        String[] actual = new String[expected.length];
        String timestamp;
        try (Connection connection = DriverManager.getConnection(url, props)) {
            connection.setReadOnly(true);
            try (PreparedStatement statement = connection.prepareStatement(SELECT)) {
                statement.setQueryTimeout(10);
                statement.setString(1, expected[0]);
                try (ResultSet rows = statement.executeQuery()) {
                    if (!rows.next()) { System.out.println("ERROR\tDATABASE"); return; }
                    for (int i = 0; i < actual.length; i++) actual[i] = rows.getString(i + 1);
                    timestamp = rows.getString(actual.length + 1);
                    if (rows.next() || !Arrays.equals(expected, actual) || timestamp == null) {
                        System.out.println("ERROR\tCONFLICT"); return;
                    }
                }
            }
        }
        System.out.println("PASS\t" + (inserted ? "INSERTED" : "EXISTING"));
        for (String value : actual) System.out.println(Base64.getEncoder().encodeToString(value.getBytes(StandardCharsets.UTF_8)));
        System.out.println(Base64.getEncoder().encodeToString(timestamp.getBytes(StandardCharsets.UTF_8)));
    }

    public static void main(String[] args) {
        try (BufferedReader input = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            Path root = Path.of(read(input));
            String[] expected = new String[9];
            for (int i = 0; i < expected.length; i++) expected[i] = read(input);
            verify(root, expected);
        } catch (SQLException error) {
            System.out.println("ERROR\t" + switch (error.getErrorCode()) {
                case 1045, 1698 -> "AUTHENTICATION";
                case 1049 -> "SCHEMA";
                default -> "DATABASE";
            });
        } catch (Exception error) {
            System.out.println("ERROR\tCONFIGURATION");
        }
    }
}
