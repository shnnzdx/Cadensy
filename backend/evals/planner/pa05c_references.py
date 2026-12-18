"""Independent review references. Never passed to the Planner or adapters."""
REFERENCES = {
    "Art Institute of Chicago": {
        "names": ["Art Institute of Chicago", "The Art Institute of Chicago"],
        "address_tokens": ["111", "Michigan"], "coordinates": (41.87944, -87.62389),
        "sources": ["https://shop.artic.edu/pages/store-information",
                    "https://en.wikipedia.org/wiki/Art_Institute_of_Chicago"]},
    "Chicago Architecture Center": {
        "names": ["Chicago Architecture Center"],
        "address_tokens": ["111", "Wacker"], "coordinates": (41.88801, -87.62362),
        "sources": ["https://www.architecture.org/visit-the-center/",
                    "https://www.wikidata.org/wiki/Q2963292",
                    "https://mapcarta.com/N6423952898"]},
    "The Metropolitan Museum of Art": {
        "names": ["The Metropolitan Museum of Art", "Metropolitan Museum of Art", "The Met", "The Met Fifth Avenue"],
        "address_tokens": ["1000", "Fifth"], "coordinates": (40.7794, -73.9631),
        "sources": ["https://www.metmuseum.org/plan-your-visit",
                    "https://en.wikipedia.org/wiki/The_Met_Fifth_Avenue"]},
    "Museum of Modern Art": {
        "names": ["Museum of Modern Art", "The Museum of Modern Art", "MoMA"],
        "address_tokens": ["11", "53"], "coordinates": (40.7617, -73.9775),
        "sources": ["https://www.moma.org/visit/",
                    "https://en.wikipedia.org/wiki/Museum_of_Modern_Art"]},
}
