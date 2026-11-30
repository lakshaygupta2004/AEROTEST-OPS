package org.example.models;
public record FlightSearchData(
        String datasetKey,
        String tripType,
        String sourceCity,
        String sourceCode,
        String destinationCity,
        String destinationCode,
        int departureOffset,
        int returnOffset,
        int adults,
        int children,
        int infants,
        String travelClass,
        String fallbackClasses) {
}
