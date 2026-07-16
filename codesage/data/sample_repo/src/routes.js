const express = require('express');
const { getUser, createUser } = require('./userService');

const app = express();

function handleGetUser(req, res) {
  const user = getUser(req.params.id);
  res.json(user);
}

const handleCreateUser = (req, res) => {
  const user = createUser(req.body);
  res.status(201).json(user);
};

app.get('/user', handleGetUser);
app.post('/user', handleCreateUser);

module.exports = app;
