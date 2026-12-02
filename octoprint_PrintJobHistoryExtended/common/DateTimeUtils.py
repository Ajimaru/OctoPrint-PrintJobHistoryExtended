def calcDurationInSeconds(endDateTime, startDateTime):
    duration = (endDateTime - startDateTime).total_seconds()
    return duration
