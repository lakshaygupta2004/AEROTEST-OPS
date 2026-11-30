package org.example.models;
import java.time.LocalDate;
public record SearchCriteria(String tripType, String sourceText, String sourceCode, String destinationText,
                             String destinationCode, LocalDate departureDate, LocalDate returnDate, int adults,
                             int children, int infants, String travelClass) {
}
