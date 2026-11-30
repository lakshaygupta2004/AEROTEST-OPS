package org.example.utils;
import java.io.*;
import java.util.*;
public final class ConfigReader {
    private static final Properties P = new Properties();
    static {
        try (InputStream in = ConfigReader.class.getClassLoader().getResourceAsStream("config.properties")) {
            if (in == null) throw new IllegalStateException("config.properties missing");
            P.load(in);
        } catch (IOException e) {
            throw new ExceptionInInitializerError(e);
        }
    }
    public static String get(String key) {
        String value = P.getProperty(key);
        if (value == null) throw new IllegalArgumentException("Missing property: " + key);
        return value.trim();
    }
    private ConfigReader() {
    }
}
