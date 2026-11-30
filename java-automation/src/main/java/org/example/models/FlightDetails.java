package org.example.models;
public record FlightDetails(String airlineName, String flightNumber, String departureTime, String arrivalTime,
                            String departureAirport, String arrivalAirport, String duration, String stops, double price,
                            String refundStatus) {
}
