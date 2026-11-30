package org.example.utils;
import org.apache.logging.log4j.*;
public final class LogUtils {
    public static Logger get(Class<?> type) {
        return LogManager.getLogger(type);
    }
    private LogUtils() {
    }
}
