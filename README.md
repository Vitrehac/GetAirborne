# GetAirborne
#### Video Demo:  <https://youtu.be/rJEjTeXhivw>
## Description
### Where did the idea come from:
First and foremost, I'd like to talk about where this idea even came from.
You see, I love flying. But flight tickets can get pretty expensive, especially when you want to leave around noon and return in the evening so you get the most of your trip.
There are plenty of flight trackers, such as Skyscanner, Google Flights and many others. One feature I was missing is being able to filter by the time of departure and arrival and get mail notifications when the price drops under your target price. For instance, you are able to set up notifications on Skyscanner, but you can't set the target price and therefore it always ends in unwanted spam. GetAirborne lets you do just that.

### Core features:
#### `Login`, `Register`
As I've learnt in CS50x, it's not the easiest task to create a web app that has to handle user accounts, primarily due to storing email addresses in a database, hashing passwords and working with these credentials throughout the entire code.

The user has to be logged in in order to save prices to watchlist. If they aren't and they attempt to press the `Track Flight` button, the site is going to redirect them to the `login` page.

For hashing passwords, I've used the werkzeug.security library (which was even used in Week 9 of the course).
The app uses email address as the account identifier so it can send users notifications about price drops.
If the user doesn't enter a valid email address that has the correct format, they get an error saying that, e.g. the `@` symbol is missing.

Naturally all of this information has to be stored in a database.
The structure is as follows: Table: `users`. Under users, there is `id` as an integer, `email` as a unique text, `password_hash` as a text and `created_at` as the current timestamp.

#### `Profile`
On the profile page, user is able to change their password by typing their old one and twice writing down the new one. They can also delete the account. In order for that to happen, they need the password, type DELETE into the field underneath and press the `Remove account` button.

#### `Index`
The index page consists of 4 buttons (or 5, if the user chooses a return flight): Departure airport, Arrival airport, Trip type, Departure date and Return date (if the user chooses a return flight).

To make the user's life easier, I've implemented automatic airport filling. To do that, I had to search for a list of international airports. Once I found it, I created an `airports` table with the airport's `code`, `name` and `city`.
In order to save API calls, I've decided to let user search one airport at a time, for instance London Heathrow instead of all the airports in London at once.

#### `Search`
The main challenge at the search page was writing the HTML code. Due to many results, I also had to work with Jinja a lot.
This page lets the user to:
1. Filter by: time of departure / arrival, number of stops, airline alliances and airlines.
2. Look at the search results.
3. Click `View Details` to see the aircraft type, legroom and a cleaner UI of the entire journey at `/search/details`.
4. Add the flight to the watchlist by clicking the `Track Flight` button.

#### `Watchlist`
Over here, the user can see their tracked flights and set the target price.
The tracked flights are scraped once per day by default through Cron, but the user can manually trigger the search as many times as they like.

### `Custom 400`
I let AI generate an image of a sad airplane so it could be shown when a 400 error occurs (you can see the image at `/static`). The main inspiration of doing this came from the custom 400 in the Week 9 of the course.

## AI Usage
From the beginning, I tried to write the code myself and only use AI for debugging.
As the whole program was getting more complex and I was slowly starting to get lost, I eventually started using it more. Turns out it would sometimes be quicker to fix some of the problems myself, especially because the AI had a small context window, so it didn't remember how did I name variables in the past and it was just hallucinating more and more.
Whilst writing this README, I've used GitHub Copilot to create some changes I knew would take me weeks to fix on my own - for instance when searching a return flight, it showed the price correctly, but the return flight wasn't displaying whatsoever. I always made sure that I understood the whole code, checked what the AI did and asked it for an explanation of the code it had created when I didn't understand it.

## What would I do differently?
To be honest, I just jumped in with the idea of making an ultimate flight tracker with all the features any other tracker has. Turns out that it wasn't the best idea for the first programming project. I should've been more realistic about what I'm capable of and set the scope of the project before I dived deep into it. Originally, I even planned to do a multi-city search with flexible dates which I could have probably done with AI, but when I thought about it more, I was sure AI would do all the hard work for me and it would bring no value whatsoever. After tons of such fails and plenty of weeks working on this project, I finally grabbed my iPad and sketched out all the subpages. You can see them in the `/archive/images_sketches` folder alongside some of the old programs I just decided not to use. It's interesting to see how many functions and pages have I dumped just because they didn't make any sense in the end.

## Problems & challenges I came across
First problems came when I was learning how to use the API key and figuring out the structure of the JSON data it was returning. Throughout the project, I had to make large adjustments to the database, which took me a lot of time, especially because I always needed to make sure that no important information is being deleted. There were also a lot of problems with the user's preferred times of departure and arrival, especially handling the user's decision between one-way or return. One of the challenges was also writing CSS after I've written hundreds, if not thousands of lines of HTML code. I should've started writing the CSS earlier and not leave it as one of the last things to do on the TODO list.

## What I've learnt
I should start with simple things and build up to the harder ones. Some of the features for GetAirborne I've decided not to implement into the Final project MVP may come in the future, once my skills get better. As I'm finishing this project, I feel like I'm now comfortable writing code mostly in Python, HTML and CSS (and even C, which I decided not to use in GetAirborne as the speed of the app wouldn't change that much, but writing the code would take much longer). I now also understand how APIs work and how tricky implementing them can be.
