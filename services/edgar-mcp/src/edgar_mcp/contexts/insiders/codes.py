"""What each transaction code of Forms 4 and 5 means, as the forms' instructions define it."""

TRANSACTION_CODES = {
    "P": "Open-market or private purchase",
    "S": "Open-market or private sale",
    "A": "Grant or award from the company",
    "D": "Sale or transfer back to the company",
    "F": "Shares withheld to pay an exercise price or tax",
    "I": "Discretionary transaction",
    "M": "Exercise or conversion of an option or other derivative",
    "C": "Conversion of a derivative",
    "E": "Expiration of a short derivative position",
    "H": "Expiration or cancellation of a long derivative position",
    "O": "Exercise of an out-of-the-money derivative",
    "X": "Exercise of an in-the-money or at-the-money derivative",
    "G": "Gift",
    "L": "Small acquisition",
    "W": "Acquired or disposed of by will or inheritance",
    "Z": "Deposit into or withdrawal from a voting trust",
    "J": "Other acquisition or disposition",
    "K": "Equity swap or similar instrument",
    "U": "Shares tendered in a change of control",
    "V": "Reported voluntarily, earlier than required",
}
