you> hello there
agent> Hello! How can I assist you today?
you> how is the weather today in Riyadh?
agent> I don't have real-time access to current weather data. To find out the weather in Riyadh today, you can check a reliable weather website or app like Weather.com, AccuWeather, or use a voice assistant on your device.
you> What city did i ask you for?
agent> I don't see any mention of a city in our conversation so far. Could you please tell me which city you're referring to?
you> quit
---
config:
  flowchart:
    curve: linear
---
graph TD;
        __start__([<p>__start__</p>]):::first
        model(model)
        __end__([<p>__end__</p>]):::last
        __start__ --> model;
        model --> __end__;
        classDef default fill:#f2f0ff,line-height:1.2
        classDef first fill-opacity:0
        classDef last fill:#bfb6fc

Press any key to continue . . .