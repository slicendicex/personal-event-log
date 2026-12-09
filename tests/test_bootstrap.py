def test_package_importable():
    import personal_event_log
    assert personal_event_log.__name__ == "personal_event_log"
