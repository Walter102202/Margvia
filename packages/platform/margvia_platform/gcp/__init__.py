"""GCP adapters for the Margvia platform ports.

Do not import adapter classes here: every ``google.cloud`` import must stay
lazy (inside adapter modules' functions/constructors) so that local mode
never loads Google Cloud client libraries.
"""
