Add two things to the packing list page (`python3 server.py` starts it on http://127.0.0.1:8432):

- A checkbox labelled "Hide packed", above the list. While it's ticked, packed items can't be seen; unticking it shows them again. It applies at once: an item ticked as packed while "Hide packed" is on disappears straight away.
- A line in an element with the id `count` that always says how many items are packed, such as "2 of 5 packed". It counts every item, hidden or not, and stays right when an item is ticked, unticked or added.

The page starts with "Hide packed" off. Keep the rest as it is, and don't add any libraries.
