package org.example.models;
public record FareDetails(String fareName, double farePrice, String travellerText, String cabinBaggage,
                          String checkInBaggage, String changeInformation, String benefits, int cardIndex) {
}
